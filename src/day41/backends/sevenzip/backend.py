"""7z and ARJ through the free ``7z`` program (ADR 0011).

libarchive reads neither ARJ nor encrypted 7z archives. Rules for calling 7z: "-spd"
turns wildcards off, "--" ends the switches, and passwords go through stdin. A bare
"-p" makes it ask when creating, but means an empty password when reading.
"""

from __future__ import annotations

import codecs
import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path

from day41.backends.base import Capability
from day41.backends.libarchive.client import DEVICES, check_password
from day41.backends.shared.after import Snapshot, snapshot
from day41.backends.shared.choose import Chosen, choose
from day41.backends.shared.files import rename_new
from day41.backends.shared.finish import delete_archive, delete_sources
from day41.backends.shared.sources import Sources, find_sources, shown, stored_as
from day41.backends.shared.stage import (
    UNPACK_ENTRIES,
    deliver,
    free_space,
    staging,
    stored_name,
    unpack_limit,
)
from day41.backends.shared.swap import new_folder
from day41.backends.shared.unsupported import NoRecovery
from day41.backends.shared.volumes_other import publish, refuse_existing
from day41.core import formats, split
from day41.core.formats import Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    PathMode,
    Progress,
    ProgressCallback,
    Report,
)
from day41.process.landlock import SYSTEM_PATHS, Limits
from day41.process.runner import RunResult, run

_READ = Capability.LIST | Capability.TEST | Capability.EXTRACT
_CHANGE = Capability.CREATE | Capability.UPDATE | Capability.EDIT
_SIGNATURE = b"7z\xbc\xaf\x27\x1c"
_ARJ = b"\x60\xea"
_PERCENT = re.compile(r"(\d{1,3})%")
_LEVELS = (0, 1, 3, 5, 7, 9)
_DETAIL = 2000
_PROBLEMS = 50
# How often the disk is looked at while 7z extracts, and the least time between counts.
_WATCH = 0.1
_COUNT = 1.0
# "ERROR: CRC Failed in encrypted file. Wrong password? : path"
_BROKEN = re.compile(r"^ERROR: ((?:CRC Failed|Data Error|Unexpected end)[^:]*) : (.+)$", re.M)
_TROUBLE = re.compile(r"^(?:ERROR|WARNING): (.+)$", re.M)
# 7z counts these as an error; the rest of the archive is fine.
_LINK = "Dangerous link path was ignored"


def _failure(result: RunResult, text: str, password: str | None) -> ArchiveError:
    if result.cancelled:
        return ArchiveError(ErrorKind.CANCELLED)
    if password:
        text = text.replace(password, "***")
    lines = [line for line in text.split("\n") if re.search("error|cannot|can't", line, re.I)]
    detail = "\n".join(lines)[-_DETAIL:]
    low = text.lower()
    # Without a password on stdin 7z asks, meets the end of it and gives up.
    if not password and ("enter password" in low or "wrong password" in low):
        kind = ErrorKind.PASSWORD_REQUIRED
    elif "wrong password" in low:
        kind = ErrorKind.WRONG_PASSWORD
    elif "no space left" in low or "disk full" in low:
        kind = ErrorKind.WRITE
    elif result.exit_code == 8 or "can't allocate" in low:
        kind = ErrorKind.MEMORY
    elif result.exit_code == 7:
        kind = ErrorKind.USAGE
    else:
        kind = ErrorKind.BAD_ARCHIVE
    return ArchiveError(kind, detail, result.exit_code)


def _holds_more(folder: Path, limit: int) -> bool:
    """Whether more than ``limit`` files and folders lie below ``folder``."""
    seen = 0
    waiting = [os.fspath(folder)]
    while waiting:
        try:
            with os.scandir(waiting.pop()) as found:
                for item in found:
                    seen += 1
                    if seen > limit:
                        return True
                    if item.is_dir(follow_symlinks=False):
                        waiting.append(item.path)
        except OSError:  # gone meanwhile, or the stored mode forbids reading
            continue
    return False


@contextmanager
def _limited(
    stage: Path, space: Callable[[Path], int], caller: JobControl
) -> Iterator[tuple[JobControl, Callable[[], None]]]:
    """7z has no limit of its own, so what it writes is watched.

    Yields the control to run it with, which follows the caller's and also stops 7z at
    a limit, and a check to call afterwards. That check raises ``LIMIT``; the caller's
    own cancel event is left alone. Bytes are measured as the drop in free space since
    the start, so others writing to the same disk count too.
    """
    start = space(stage)
    limit = unpack_limit(start)
    control = JobControl()
    done = threading.Event()
    reached: list[str] = []

    def measure(count: bool) -> None:
        if start - space(stage) > limit:
            reached.append("the archive unpacks to more than the free space")
        elif count and _holds_more(stage, UNPACK_ENTRIES):
            reached.append("the archive holds more files than can be extracted here")

    def follow() -> None:
        if caller.cancel.is_set() or reached:
            control.stop()
        elif caller.paused:
            control.pause()
        else:
            control.resume()

    def watch() -> None:
        due = time.monotonic() + _COUNT
        while not done.wait(_WATCH):
            began = time.monotonic()
            count = began >= due
            with suppress(OSError):  # the thread has to live: it forwards a cancel
                measure(count)
            if count:  # a count of very many files takes a while: do it less often
                now = time.monotonic()
                due = now + max(_COUNT, 10 * (now - began))
            follow()

    def check() -> None:
        # A fast 7z is done before the watcher has looked.
        if not reached and not caller.cancel.is_set():
            measure(True)
        if reached and not caller.cancel.is_set():
            raise ArchiveError(ErrorKind.LIMIT, reached[0])

    follow()
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield control, check
    finally:
        done.set()
        watcher.join()


def _local_ns(text: str) -> int | None:
    """7z prints local time, with up to nine decimals."""
    whole, _, part = text.partition(".")
    try:
        seconds = int(datetime.strptime(whole, "%Y-%m-%d %H:%M:%S").timestamp())
    except (ValueError, OverflowError):
        return None
    return seconds * 1_000_000_000 + int(part.ljust(9, "0")[:9] or 0)


def _entry(fields: dict[str, str]) -> ArchiveEntry:
    flags = fields.get("Attributes", "")
    unix = next((word for word in flags.split() if len(word) == 10), "")
    encrypted = fields.get("Encrypted") == "+"

    def number(key: str) -> int | None:
        value = fields.get(key, "")
        return int(value) if value.isdecimal() else None

    is_dir = fields.get("Folder") == "+" or flags.startswith("D") or unix.startswith("d")
    return ArchiveEntry(
        path=fields["Path"].rstrip("/"),
        is_dir=is_dir,
        size=number("Size") or 0,
        packed_size=number("Packed Size"),
        mtime_ns=_local_ns(fields.get("Modified", "")),
        crc=fields.get("CRC") or None if not encrypted else None,
        attributes=unix,
        encrypted=encrypted,
        # 7z does not say where it leads.
        link_target="?" if unix.startswith("l") else None,
    )


def parse(text: str) -> tuple[dict[str, str], list[ArchiveEntry]]:
    """The archive's own fields and its entries, from ``7z l -slt``. 7z replaces control
    characters in names, so a name cannot imitate a field."""
    head, _, body = text.partition("\n----------\n")
    about = dict(line.split(" = ", 1) for line in head.split("\n") if " = " in line)
    entries = []
    for block in body.split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            key, sign, value = line.partition(" = ")
            if sign:
                fields.setdefault(key, value)
        if "Path" in fields:
            entries.append(_entry(fields))
    return about, entries


class SevenZipBackend(NoRecovery):
    def __init__(
        self, program: str | None = None, space: Callable[[Path], int] = free_space
    ) -> None:
        self._program = program
        self._free_space = space

    @property
    def program(self) -> str:
        found = self._program or shutil.which("7z") or shutil.which("7zz")
        if found is None:
            raise ArchiveError(ErrorKind.TOOL_MISSING, "7z")
        return found

    @property
    def capabilities(self) -> Capability:
        return _READ | (Capability.CREATE if self.creatable else Capability.NONE)

    def abilities(self, format_name: str) -> Capability:
        return _READ | _CHANGE if format_name == "7z" else _READ

    @property
    def creatable(self) -> tuple[Format, ...]:
        try:
            return (formats.SEVEN_ZIP,) if self.program else ()
        except ArchiveError:
            return ()

    @property
    def splits(self) -> tuple[Format, ...]:
        """The formats written as volumes. ZIP only so: libarchive writes whole ones."""
        return (formats.SEVEN_ZIP, formats.ZIP) if self.creatable else ()

    def can_open(self, archive: Path) -> bool:
        try:
            if not archive.is_file():
                return False
            with archive.open("rb") as stream:
                head = stream.read(6)
        except OSError:
            return False
        if head.startswith(_SIGNATURE) or split.is_split(archive):
            return True
        if split.earlier(archive.name):  # "x.z01": read from "x.zip" (volumes.first)
            return split.last_part(archive) is not None
        return head.startswith(_ARJ) and archive.suffix.lower() == ".arj"

    def _run(
        self,
        arguments: list[str],
        password: str | None,
        read: list[str],
        write: list[str],
        cwd: Path | None = None,
        progress: ProgressCallback = lambda _: None,
        control: JobControl | None = None,
        cancel: threading.Event | None = None,
        repeat: int = 1,
    ) -> tuple[RunResult, str]:
        check_password(password)
        program = self.program
        decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
        kept: list[str] = []
        shown_percent = -1

        def on_stdout(data: bytes) -> None:
            nonlocal shown_percent
            text = decoder.decode(data)
            kept.append(text)
            found = _PERCENT.findall(text) if "-bsp1" in arguments else []
            if found and (percent := min(int(found[-1]), 100)) != shown_percent:
                shown_percent = percent
                progress(Progress(total_percent=percent))

        secret = f"{password}\n".encode() * repeat if password else None
        try:
            result = run(
                [program, *arguments],
                stdin=secret,
                cwd=cwd or "/",
                control=control,
                cancel=cancel,
                on_stdout=on_stdout,
                limits=Limits(
                    (*SYSTEM_PATHS, program, os.path.realpath(program), *read), (*write, *DEVICES)
                ),
            )
        except OSError as error:
            raise ArchiveError(ErrorKind.TOOL_MISSING, str(error.strerror)) from error
        text = "".join(kept) + "\n" + result.stderr.decode("utf-8", "surrogateescape")
        return result, text

    @staticmethod
    def _place(archive: Path) -> tuple[Path, list[str]]:
        path = Path(os.path.abspath(archive))
        try:
            with path.open("rb"):
                pass
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
        if split.is_split(path):  # the others are beside it
            return path, [str(path.parent)]
        return path, [str(path), os.path.realpath(path)]

    def list_archive(
        self,
        archive: Path,
        password: str | None = None,
        *,
        cancel: threading.Event | None = None,
        name_encoding: str = "",  # 7z and ARJ names are left as 7z reads them
    ) -> ArchiveListing:
        path, read = self._place(archive)
        arguments = ["l", "-slt", "-spd", "-sccUTF-8"]
        result, text = self._run([*arguments, "--", str(path)], password, read, [], cancel=cancel)
        about, entries = parse(text)
        if result.cancelled or (result.exit_code != 0 and not entries):
            raise _failure(result, text, password)
        damaged = result.exit_code != 0
        warnings = ["the archive is damaged"] if damaged else []
        volume = split.is_split(path)
        # A name of its own: what can be done with a whole ZIP cannot be done here.
        kind = about.get("Type", "?")
        if found := split.numbered(path.name):
            kind = f"{found[0].rpartition('.')[2]}.{found[1]:03}".upper()
        elif volume:
            kind = "ZIP.Z01"
        return ArchiveListing(
            archive=archive,
            format_name={"7z": "7z", "Arj": "ARJ"}.get(kind, kind.upper()),
            entries=entries,
            solid=about.get("Solid") == "+",
            # The window only passes a password on when the list could not be read without.
            headers_encrypted=password is not None,
            volume=volume,
            warnings=warnings,
            damaged=damaged,
        )

    def test(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        path, read = self._place(archive)
        arguments = ["t", "-spd", "-sccUTF-8", "-bsp1"]
        result, text = self._run(
            [*arguments, "--", str(path)], password, read, [], None, progress, control
        )
        outcome = self._outcome(result, text, password)
        files = re.search(r"^Files: (\d+)$", text, re.M)
        single = "Everything is Ok" in text
        outcome.files_done = int(files[1]) if files else int(single)
        return outcome

    def _outcome(self, result: RunResult, text: str, password: str | None) -> Report:
        """Raises unless there is only trouble with single files."""
        broken = _BROKEN.findall(text)
        guess = any("Wrong password" in message for message, _ in broken)
        only_items = broken or _LINK in text or "Cannot open output file" in text
        if result.cancelled or result.exit_code not in (0, 1, 2) or guess:
            raise _failure(result, text, password)
        if result.exit_code == 2 and (not only_items or "No space left" in text):
            raise _failure(result, text, password)
        problems = [line.strip() for line in _TROUBLE.findall(text)][:_PROBLEMS]
        worst = None
        if broken:
            worst = ErrorKind.CHECKSUM
        elif result.exit_code == 2:
            worst = ErrorKind.CREATE
        elif result.exit_code == 1:
            worst = ErrorKind.WARNING
        return Report(problems=problems if worst else [], worst=worst)

    def extract(
        self,
        options: ExtractOptions,
        progress: ProgressCallback,
        control: JobControl,
        on_conflict: ConflictCallback,
    ) -> Report:
        path, read = self._place(options.archive)
        password = options.password
        arguments = ["x", "-y", "-spd", "-sccUTF-8", "-bsp1"]
        with staging(options) as (stage, destination):
            with _limited(stage, self._free_space, control) as (watched, check):
                result, text = self._run(
                    [*arguments, "--", str(path), *_wanted(options.entries)],
                    password,
                    read,
                    [str(stage)],
                    stage,
                    progress,
                    watched,
                )
                check()
            outcome = self._outcome(result, text, password)
            if not options.keep_broken:
                for _, name in _BROKEN.findall(text):
                    try:
                        os.unlink(stage / stored_name(name))
                    except OSError:
                        pass
            for name in options.entries or []:
                if outcome.ok and not os.path.lexists(stage / stored_name(name)):
                    outcome.problems.append(f"it did not come out of the archive: {name}")
                    outcome.worst = ErrorKind.NO_FILES
            deliver(stage, destination, options, on_conflict, outcome, control)
            if options.delete_archive:
                listing = self.list_archive(path, password, cancel=control.cancel)
                parts = split.whole_set(path) if listing.volume else []
                delete_archive(options, path, listing, outcome, parts)
        return outcome

    def create(
        self, options: CreateOptions, progress: ProgressCallback, control: JobControl
    ) -> Report:
        target = Path(os.path.abspath(options.archive))
        if os.path.lexists(target):
            from day41.backends.sevenzip import edit

            return edit.add(self, options, self._free_space, progress, control)
        kind = formats.by_name(target.name)
        size = options.volume_bytes
        if kind is not formats.SEVEN_ZIP and not (kind is formats.ZIP and size):
            raise ArchiveError(ErrorKind.USAGE, f"not a format to create: {target.name}")
        zipped = kind is formats.ZIP
        unable = zipped and (options.comment or options.encrypt_names)
        if unable or options.into or options.path_mode is PathMode.NONE:
            raise ArchiveError(ErrorKind.USAGE, "7z cannot do that here")
        if os.path.lexists(target):
            raise ArchiveError(ErrorKind.CREATE, f"already exists: {target}")
        if size:
            refuse_existing(target)
        sources = find_sources(options)
        try:
            chosen = choose(options, sources)
            before: Snapshot = {}
            if options.after is not AfterArchiving.KEEP:
                before = snapshot(sources.items)
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename}") from error
        if not chosen.items:
            raise ArchiveError(ErrorKind.NO_FILES, "nothing to add")
        password = options.password
        arguments = ["a", "-tzip" if zipped else "-t7z", "-y", "-spd", "-sccUTF-8", "-scsUTF-8"]
        arguments += ["-bsp1", f"-mx={_LEVELS[options.level]}"]
        # "-mcu": names as UTF-8. 7z rejects "-ms" and "-mhe" for ZIP.
        arguments.append("-mcu=on" if zipped else f"-ms={'on' if options.solid else 'off'}")
        if size:
            arguments.append(f"-v{size}b")
        if not options.follow_symlinks:
            arguments.append("-snl")
        if options.threads:
            arguments.append(f"-mmt={options.threads}")
        if password:
            # Without "-mem" 7z gives a ZIP the old, broken ZipCrypto.
            hidden = f"-mhe={'on' if options.encrypt_names else 'off'}"
            arguments += ["-p", "-mem=AES256" if zipped else hidden]
        with new_folder(target) as stage:
            base, names = _names(options, sources, chosen)
            listed = stage / "names"
            listed.write_bytes("\n".join(names).encode())
            made = stage / ("new.zip" if zipped else "new.7z")
            result, text = self._run(
                [*arguments, f"-i@{listed}", "--", str(made)],
                password,
                ["/"],
                [str(stage)],
                Path(base),
                progress,
                control,
                repeat=2,
            )
            if result.cancelled or result.exit_code not in (0, 1):
                raise _failure(result, text, password)
            outcome = Report(files_done=sum(not os.path.isdir(p) for p, _ in chosen.items))
            if result.exit_code == 1:
                outcome.problems = [line for line in _TROUBLE.findall(text) if line][:_PROBLEMS]
                outcome.worst = ErrorKind.WARNING
            if options.test_after or options.after is not AfterArchiving.KEEP:
                written = made.with_name(f"{made.name}.001") if size else made
                tested = self.test(written, password, progress, control)
                if not tested.ok:
                    raise ArchiveError(ErrorKind.CHECKSUM, "\n".join(tested.problems))
            if control.cancel.is_set():
                raise ArchiveError(ErrorKind.CANCELLED)
            archive = target
            if size:
                archive = publish(made, target)
            else:
                try:
                    rename_new(made, target)
                except OSError as error:
                    raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target}") from error
        if sources.special:
            outcome.problems += [
                f"not archived, a pipe, socket or device: {shown(path)}" for path in sources.special
            ]
            outcome.worst = outcome.worst or ErrorKind.WARNING
        if options.after is not AfterArchiving.KEEP:
            listing = self.list_archive(archive, password, cancel=control.cancel)
            stored = {i: stored_as(i, sources.base, options.path_mode) for i in before}
            try:
                delete_sources(options, before, stored, listing, outcome, 1000)
            except OSError as error:
                raise ArchiveError(
                    ErrorKind.DELETE, f"{error.strerror}: {error.filename}"
                ) from error
        return outcome

    # Editing (edit.py), on a private copy that is checked before it is swapped in.

    def delete(
        self,
        archive: Path,
        entries: list[str],
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        from day41.backends.sevenzip import edit

        return edit.delete(self, archive, entries, password, self._free_space, progress, control)

    def rename(
        self,
        archive: Path,
        old: str,
        new: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        from day41.backends.sevenzip import edit

        return edit.rename(self, archive, old, new, password, self._free_space, progress, control)

    def set_comment(self, *_: object) -> Report:
        raise ArchiveError(ErrorKind.USAGE, "7z archives have no comment")


def _wanted(entries: list[str] | None) -> list[str]:
    """Names to hand to 7z. Empty means: extract all and choose afterwards."""
    names = [entry.rstrip("/") for entry in entries or []]
    plain = all(n.isprintable() and n and n[0] not in "@-" and n == stored_name(n) for n in names)
    return names if plain and sum(len(n.encode()) + 9 for n in names) < 100_000 else []


def _names(options: CreateOptions, sources: Sources, chosen: Chosen) -> tuple[str, list[str]]:
    """The folder to start from and what to pack below it."""
    base = "/" if options.path_mode is PathMode.FULL else sources.base
    if chosen.filtered or sources.special:
        # A folder would bring everything in it along, so only files and empty folders.
        paths = [p for p, _ in chosen.items if not _is_folder(p) or not os.listdir(p)]
    else:
        paths = [os.path.join(sources.base, name) for name in sources.names]
    names = [os.path.relpath(path, base) for path in paths]
    if any("\n" in name or "\r" in name or '"' in name for name in names):
        raise ArchiveError(ErrorKind.ENCODING, "7z cannot be given a name with a line break")
    return base, names


def _is_folder(path: str) -> bool:
    return os.path.isdir(path) and not os.path.islink(path)
