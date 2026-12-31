"""Create and update archives."""

from __future__ import annotations

import os
import re
import stat
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from day41.backends.rar import linux
from day41.backends.rar.after import Snapshot, remove_sources, snapshot
from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.files import remove_tree, rename_new
from day41.backends.rar.job import run_engine
from day41.backends.rar.member import encode_comment, read_extra, write_extra
from day41.backends.rar.swap import private_copy
from day41.core.metadata import MEMBER_NAME
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    JobControl,
    PathMode,
    ProgressCallback,
    Report,
    UpdateMode,
)

_COMMANDS = {UpdateMode.ADD_REPLACE: "a", UpdateMode.ADD_UPDATE: "u", UpdateMode.FRESHEN: "f"}
_GIB = 1024**3
# The engine finished and the archive is usable; trouble is with single files.
_KEPT = frozenset({0, 1, 6})
Lister = Callable[[Path], ArchiveListing]


def memory_need(dictionary: int) -> int:
    """The manual's rough figures: 7 times the dictionary at 1 GB, 1.5 times at 64 GB."""
    share = min(max((dictionary - _GIB) / (63 * _GIB), 0.0), 1.0)
    return int(dictionary * (7.0 - 5.5 * share))


def available_memory() -> int | None:
    try:
        text = Path("/proc/meminfo").read_text()
    except OSError:
        return None
    found = re.search(r"^MemAvailable:\s+(\d+) kB", text, re.MULTILINE)
    return int(found[1]) * 1024 if found else None


def _walk(source: str) -> Iterator[str]:
    yield source
    if stat.S_ISDIR(os.lstat(source).st_mode):
        with os.scandir(source) as found:
            for item in found:
                yield from _walk(item.path)


def _check_name(path: str) -> bool:
    """False for a pipe, socket or device. The engine leaves out names that are
    not UTF-8 and still reports success."""
    try:
        path.encode()
    except UnicodeEncodeError:
        raise ArchiveError(
            ErrorKind.ENCODING, f"the name is not valid UTF-8: {_shown(path)}"
        ) from None
    mode = os.lstat(path).st_mode
    return stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)


def _shown(path: str) -> str:
    return path.encode("utf-8", "backslashreplace").decode()


def _check_wildcard(base: str, name: str) -> None:
    """rar expands * and ? in names and has no way to escape them."""
    folder = base
    for part in name.split(os.sep):
        if "*" in part or "?" in part:
            pattern = part.replace("[", "[[]")
            with os.scandir(folder) as found:
                matches = [item.name for item in found if fnmatchcase(item.name, pattern)]
            if matches != [part]:
                raise ArchiveError(
                    ErrorKind.WILDCARD,
                    f"{part!r} would also match other names; add its folder or rename it",
                )
        folder = os.path.join(folder, part)


@dataclass(slots=True)
class _Sources:
    base: str
    names: list[str]  # relative to base
    items: list[str]  # every file, folder and link below them
    special: list[str]


def _sources(options: CreateOptions) -> _Sources:
    if not options.sources:
        raise ArchiveError(ErrorKind.NO_FILES, "nothing to add")
    archive = os.path.realpath(options.archive)
    paths = list(dict.fromkeys(os.path.abspath(source) for source in options.sources))
    items: list[str] = []
    special: list[str] = []
    kept: list[str] = []
    try:
        for path in paths:
            if path == os.sep:
                raise ArchiveError(ErrorKind.USAGE, "the whole file system cannot be a source")
            for item in _walk(path):
                (items if _check_name(item) else special).append(item)
            if not os.path.islink(path) and os.path.realpath(path) == archive:
                raise ArchiveError(ErrorKind.USAGE, "the archive cannot be added to itself")
            if path not in special:
                kept.append(path)
        if not kept:
            raise ArchiveError(ErrorKind.NO_FILES, "nothing that can be archived")
        base = os.path.commonpath([os.path.dirname(path) for path in kept])
        names = [os.path.relpath(path, base) for path in kept]
        for name in names:
            _check_wildcard(base, name)
        if options.update_mode is UpdateMode.SYNCHRONIZE:
            # What the engine cannot read it would remove from the archive.
            for item in items:
                if os.path.isfile(item) and not os.path.islink(item):
                    with open(item, "rb"):
                        pass
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename!r}") from error
    return _Sources(base, names, items, special)


def stored_as(path: str, base: str, mode: PathMode, into: str = "") -> str:
    if into:
        return f"{into.strip('/')}/{stored_as(path, base, mode)}"
    if mode is PathMode.FULL:
        return path.lstrip(os.sep)
    if mode is PathMode.NONE:
        return os.path.basename(path)
    return os.path.relpath(path, base)


def _date(stamp_ns: int) -> str:
    return time.strftime("%Y%m%d%H%M%S", time.localtime(stamp_ns // 1_000_000_000))


def _masks(masks: list[str]) -> list[str]:
    for mask in masks:
        # "-x@name" would read a list of masks from a file.
        if not mask or mask.startswith("@") or ";" in mask or "\0" in mask:
            raise ArchiveError(ErrorKind.USAGE, f"not a usable mask: {mask!r}")
    return masks


def _extra_switches(options: CreateOptions) -> list[str]:
    switches = [f"-x{mask}" for mask in _masks(options.exclude)]
    if options.store_only:
        switches.append("-ms" + ";".join(_masks(options.store_only)))
    if options.into:
        if "\0" in options.into or ".." in options.into.split("/"):
            raise ArchiveError(ErrorKind.USAGE, "not a folder inside an archive")
        switches.append(f"-ap{options.into.strip('/')}")
    if options.path_mode is PathMode.FULL:
        switches.append("-ep2")
    elif options.path_mode is PathMode.NONE:
        switches.append("-ep")
    if options.update_mode is UpdateMode.SKIP_EXISTING:
        switches.append("-o-")
    if options.update_mode is UpdateMode.SYNCHRONIZE:
        switches += ["-u", "-as"]
    if not options.store_mtime:
        switches.append("-tsm-")
    if options.store_ctime:
        switches.append("-tsc")
    if options.store_atime:
        switches.append("-tsa")
    if options.preserve_atime:
        switches.append("-tsp")
    if options.newer_than_ns is not None:
        switches.append(f"-ta{_date(options.newer_than_ns)}")
    if options.older_than_ns is not None:
        switches.append(f"-tb{_date(options.older_than_ns)}")
    if options.keep_versions is not None:
        switches.append(f"-ver{options.keep_versions or ''}")
    if options.quick_open is not None:
        switches.append("-qo+" if options.quick_open else "-qo-")
    if options.blake2:
        switches.append("-htb")
    if options.identical_as_references:
        switches.append("-oi")
    if options.hard_links:
        switches.append("-oh")
    if options.store_owner:
        switches.append("-ow")
    if options.threads is not None:
        if not 1 <= options.threads <= 64:
            raise ArchiveError(ErrorKind.USAGE, "threads must be 1 to 64")
        switches.append(f"-mt{options.threads}")
    return switches


def _switches(options: CreateOptions, secret: bytes | None) -> list[str]:
    if not 0 <= options.level <= 5:
        raise ArchiveError(ErrorKind.USAGE, "the compression level must be 0 to 5")
    switches = ["-cfg-", "-idc", "-c-", f"-m{options.level}", *_extra_switches(options)]
    if not options.follow_symlinks:
        switches.append("-ol")
    if options.dictionary_bytes is not None:
        need, free = memory_need(options.dictionary_bytes), available_memory()
        if free is not None and need > free:
            raise ArchiveError(
                ErrorKind.MEMORY,
                f"this dictionary needs about {need >> 20} MB, {free >> 20} MB is available",
            )
        switches.append(f"-md{options.dictionary_bytes // 1024}k")
    switches.append("-s" if options.solid else "-s-")
    if options.volume_bytes is not None:
        switches.append(f"-v{options.volume_bytes}b")
    if options.recovery_percent is not None:
        switches.append(f"-rr{options.recovery_percent}p")
    if options.recovery_volumes is not None:
        if options.volume_bytes is None or options.recovery_volumes < 1:
            raise ArchiveError(ErrorKind.USAGE, "recovery volumes need an archive in volumes")
        switches.append(f"-rv{options.recovery_volumes}")
    if options.test_after:
        switches.append("-t")
    # Never "-p-" here: when adding, rar takes it as the password "-".
    if secret:
        switches.append("-hp" if options.encrypt_names else "-p")
    return switches


def create(
    engine: RarEngine,
    options: CreateOptions,
    progress: ProgressCallback,
    control: JobControl,
    lister: Lister,
    free: Callable[[Path], int],
) -> Report:
    secret = check_password(options.password)
    switches = _switches(options, secret)
    sources = _sources(options)
    base, names = sources.base, sources.names
    target = Path(os.path.abspath(options.archive))
    command = _COMMANDS.get(options.update_mode, "a")
    # The engine asks twice when creating, and once more to test.
    stdin = None if secret is None else secret * (4 if options.test_after else 2)
    existing = os.path.lexists(target)
    sync = existing and options.update_mode is UpdateMode.SYNCHRONIZE
    if options.keep_linux_metadata:
        if any(os.path.basename(item) == MEMBER_NAME for item in sources.items):
            raise ArchiveError(ErrorKind.USAGE, f"{MEMBER_NAME} is taken; rename that file")
    records = {}
    if options.keep_linux_metadata:
        for item in sources.items:
            if record := linux.collect(item):
                records[stored_as(item, base, options.path_mode, options.into)] = record

    # Before the engine reads anything, so that later changes show.
    before: Snapshot = {}
    if options.after is not AfterArchiving.KEEP:
        try:
            before = snapshot(sources.items)
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename}") from error
    with tempfile.TemporaryDirectory(prefix="day41-meta-") as holder:
        extra = Path(holder) / MEMBER_NAME
        comment: list[str] = []
        if options.comment is not None:
            (Path(holder) / "comment").write_bytes(encode_comment(options.comment))
            comment = [f"-z{Path(holder) / 'comment'}"]
        if records:
            extra.write_bytes(linux.encode(records))

        def call(archive: Path, more: list[str], cwd: str, members: list[str]) -> Report:
            # The engine's temporary file would else end up among the sources.
            argv = [str(engine.path), command, *switches, *comment, *more, f"-w{archive.parent}"]
            argv += ["-@", "--", str(archive), *members]
            result, done = run_engine(argv, stdin, cwd, progress, control)
            # 10: nothing needed doing, which these two modes are content with.
            content = existing and options.update_mode in (
                UpdateMode.SYNCHRONIZE,
                UpdateMode.SKIP_EXISTING,
            )
            kept = _KEPT | {10} if content else _KEPT
            if result.cancelled or result.exit_code not in kept:
                raise failure(result, secret)
            outcome = report(result, secret)
            if result.exit_code == 10:
                outcome.worst, outcome.problems = None, []
            outcome.files_done = done
            return outcome

        if sum(len(os.fsencode(name)) + 9 for name in names) > os.sysconf("SC_ARG_MAX") // 2:
            raise ArchiveError(ErrorKind.LIMIT, "too many sources; add their folder instead")

        if existing:
            if options.volume_bytes is not None:
                raise ArchiveError(ErrorKind.CREATE, f"already exists: {target}")
            real = Path(os.path.realpath(target))
            _require_rar(real)
            listing = lister(real)
            has_extra = any(entry.path == MEMBER_NAME for entry in listing.entries)
            if not (has_extra or records or sync):
                # The engine works on a temporary copy of an existing archive.
                outcome = call(real, [], base, names)
            else:
                walked = {
                    stored_as(item, base, options.path_mode, options.into) for item in sources.items
                }
                with private_copy(real, control, free, progress, 200) as work:
                    old = (
                        read_extra(engine, work.path, work.stage, secret, control)
                        if has_extra
                        else {}
                    )
                    outcome = call(work.path, [], base, names)
                    if not work.path.exists():
                        raise ArchiveError(ErrorKind.NO_FILES, "this would empty the archive")
                    if has_extra or records:
                        final = {entry.path for entry in lister(work.path).entries}
                        merged = {
                            name: record
                            for name, record in (old or {}).items()
                            if name in final and name not in walked
                        }
                        merged.update({n: r for n, r in records.items() if n in final})
                        if old is None:
                            outcome.problems.append("the old Linux properties were unreadable")
                        write_extra(engine, work.path, work.stage, merged, secret, control)
                    work.commit(control)
        else:
            outcome = _create_new(
                options, target, sources, extra if records else None, holder, call
            )

    if options.after is not AfterArchiving.KEEP:
        try:
            _remove(engine, options, target, sources, before, outcome, existing, lister, control)
        except OSError as error:
            raise ArchiveError(ErrorKind.DELETE, f"{error.strerror}: {error.filename}") from error
    if sources.special:
        outcome.problems += [
            f"not archived, a pipe, socket or device: {_shown(path)}" for path in sources.special
        ]
        outcome.worst = outcome.worst or ErrorKind.WARNING
    return outcome


def _remove(
    engine: RarEngine,
    options: CreateOptions,
    target: Path,
    sources: _Sources,
    before: Snapshot,
    outcome: Report,
    existing: bool,
    lister: Lister,
    control: JobControl,
) -> None:
    """Delete or wipe the sources, only after a job without any problem."""
    if sources.special or not outcome.ok or outcome.problems:
        outcome.problems.append("the sources were kept: the job had problems")
        outcome.worst = outcome.worst or ErrorKind.WARNING
        return
    if not (options.store_mtime or not existing):
        outcome.problems.append("the sources were kept: without times nothing can be compared")
        outcome.worst = ErrorKind.WARNING
        return
    first = target
    if options.volume_bytes is not None and not target.exists():
        stem = target.name[:-4] if target.name.lower().endswith(".rar") else target.name
        found = [p for p in target.parent.iterdir() if _first_part(p.name, stem)]
        first = found[0]
    secret = check_password(options.password)
    argv = [str(engine.path), "t", "-cfg-", "-idc", "-c-", "-p" if secret else "-p-"]
    result, _ = run_engine([*argv, "--", str(first)], secret, None, lambda _: None, control)
    if result.cancelled or result.exit_code != 0:
        raise failure(result, secret)
    listing = lister(first)
    stored = {
        item: stored_as(item, sources.base, options.path_mode, options.into) for item in before
    }
    kept = remove_sources(
        before,
        stored,
        listing.entries,
        options.after is AfterArchiving.WIPE,
        options.store_mtime,
    )
    if kept:
        outcome.problems += kept[:50]
        outcome.worst = ErrorKind.WARNING


def _first_part(name: str, stem: str) -> bool:
    return re.fullmatch(re.escape(stem) + r"\.part0*1\.rar", name) is not None


def _create_new(
    options: CreateOptions,
    target: Path,
    sources: _Sources,
    extra: Path | None,
    holder: str,
    call: Callable[[Path, list[str], str, list[str]], Report],
) -> Report:
    if options.update_mode is UpdateMode.FRESHEN:
        raise ArchiveError(ErrorKind.NO_FILES, "there is no archive to freshen")
    base, names = sources.base, sources.names
    stem = target.name[:-4] if target.name.lower().endswith(".rar") else target.name
    part = re.compile(re.escape(stem) + r"\.part\d+\.(?:rar|rev)")
    try:
        if options.volume_bytes is not None:
            taken = [name for name in os.listdir(target.parent) if part.fullmatch(name)]
            if taken:
                raise ArchiveError(ErrorKind.CREATE, f"already exists: {taken[0]!r}")
        stage = Path(tempfile.mkdtemp(prefix=".day41-", dir=target.parent))
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target.parent}") from error
    try:
        inside = os.path.relpath(os.path.realpath(stage), os.path.realpath(base))
        exclude = [] if inside.startswith(".." + os.sep) else [f"-x{inside}"]
        unkept = False
        members = names
        # Volumes cannot be added to afterwards. In one run, "-ep1" puts the extra
        # file in the root, but only leaves the others alone if they have no folders.
        if extra is not None and options.volume_bytes is not None:
            if options.path_mode is PathMode.RELATIVE and not any(os.sep in n for n in names):
                exclude.append("-ep1")
                members = [*names, str(extra)]
            else:
                unkept = True
        outcome = call(stage / "out.rar", exclude, base, members)
        if extra is not None and options.volume_bytes is None:
            done = outcome.files_done
            call(stage / "out.rar", [], holder, [MEMBER_NAME])
            outcome.files_done = done
        if unkept:
            outcome.problems.append(
                "Linux properties were not kept: volumes of files from different folders"
            )
            outcome.worst = outcome.worst or ErrorKind.WARNING
        made = sorted(os.listdir(stage))
        if not made:
            raise ArchiveError(ErrorKind.NO_FILES, "the engine made no archive")
        finals = [
            target if name == "out.rar" else target.parent / (stem + name.removeprefix("out"))
            for name in made
        ]
        _publish([stage / name for name in made], finals)
        return outcome
    finally:
        remove_tree(stage)


def _require_rar(path: Path) -> None:
    try:
        with path.open("rb") as stream:
            head = stream.read(4)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
    if head not in (b"Rar!", b"\x7fELF") and not head.startswith(b"MZ"):
        raise ArchiveError(ErrorKind.CREATE, f"exists and is not a RAR archive: {path}")
    if "*" in path.name or "?" in path.name:
        raise ArchiveError(ErrorKind.WILDCARD, "rename the archive: it contains * or ?")


def _publish(made: list[Path], finals: list[Path]) -> None:
    moved: list[tuple[Path, Path]] = []
    try:
        for source, final in zip(made, finals, strict=True):
            rename_new(source, final)
            moved.append((source, final))
    except OSError as error:
        for source, final in moved:
            os.replace(final, source)
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {error.filename}") from error
