"""Finds files by name and content, on disk and in archives. No Qt here.

Blocking: call from a worker thread. Nothing is ever asked: what cannot be searched
is skipped and told in the summary. Links are never followed.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import threading
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from enum import Enum, auto
from fnmatch import translate
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Protocol

from day41.core import quickread
from day41.core.formats import is_document, stem
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    ExtractOptions,
    JobControl,
    Overwrite,
    ProgressCallback,
    Report,
)

HIT_LIMIT = 10_000
SKIP_LIMIT = 1_000
_CHUNK = 1024 * 1024
# Unpacked at a time while searching the contents of an archive.
UNPACK_LIMIT = 4 * 1024**3
_KEEP_FREE = 1024**3
_SYSTEM = frozenset({"/proc", "/sys", "/dev"})
_ENCODINGS = ("utf-8", "utf-16-le", "cp1252")
_LATER_VOLUME = re.compile(
    r"\.part0*(?:[2-9]|1\d+|[2-9]\d+)\.rar$|\.r\d\d$"
    r"|\.(?:7z|zip)\.(?!001$)\d{3,}$|\.z\d\d+$",
    re.IGNORECASE,
)
# One packed file and nothing else, by its name.
_SINGLE = re.compile(r"(?<!\.tar)\.(?:gz|bz2|xz|zst|lz4|lzma|lz|z)$", re.IGNORECASE)
_PROGRAMS = (b"\x7fELF", b"MZ", b"#!")
_SELF_EXTRACTING = (".sfx", ".exe")


class Reader(Protocol):
    """The part of ``ArchiveBackend`` that a search needs."""

    def can_open(self, archive: Path) -> bool: ...

    def list_archive(self, archive: Path, password: str | None = None) -> ArchiveListing: ...

    def extract(
        self,
        options: ExtractOptions,
        progress: ProgressCallback,
        control: JobControl,
        on_conflict: ConflictCallback,
    ) -> Report: ...


@dataclass(slots=True)
class FindOptions:
    place: Path  # a folder, or one archive
    names: str = ""  # masks separated by space or ";", quotes around one with spaces
    text: str = ""
    hex: str = ""  # bytes such as "50 4B 03 04"; used instead of ``text``
    match_case: bool = False
    subfolders: bool = True
    archives: bool = True  # look inside archives met on the way
    hidden: bool = False
    inside: str = ""  # only below this folder, when ``place`` is an archive
    password: str | None = field(default=None, repr=False)  # of ``place``


@dataclass(frozen=True, slots=True)
class Hit:
    """``path`` on disk or, when ``inner`` is set, of the archive that holds it."""

    path: str
    inner: str = ""
    is_dir: bool = False
    size: int = 0
    mtime_ns: int | None = None


class Skip(Enum):
    UNREADABLE = auto()
    PASSWORD = auto()
    DAMAGED = auto()  # the archive, or something in it, could not be read
    TOO_LARGE = auto()  # to unpack here
    PROGRAM_MISSING = auto()


@dataclass(slots=True)
class FindSummary:
    hits: int = 0
    searched: int = 0  # files and folders looked at, also in archives
    skipped: list[tuple[str, Skip]] = field(default_factory=list)  # at most SKIP_LIMIT
    skipped_count: int = 0
    limited: bool = False  # stopped at HIT_LIMIT
    cancelled: bool = False


def parse_hex(text: str) -> bytes:
    """Raise ``ValueError`` unless ``text`` is whole bytes in hex."""
    return bytes.fromhex(text)


def split_masks(text: str) -> list[str]:
    found = re.findall(r'"([^"]*)"?|([^\s;"]+)', text)
    return [quoted or bare for quoted, bare in found if quoted or bare]


def name_filter(text: str) -> Callable[[str], bool]:
    """Without * or ? a mask matches any part of the name. Case never matters."""
    patterns = []
    for mask in split_masks(text):
        if mask == "*.*":  # everything, as in Windows
            mask = "*"
        if not any(c in mask for c in "*?"):
            mask = f"*{mask}*"
        # Only * and ? are special: a "[" in a name is just that.
        patterns.append(translate(mask.casefold().replace("[", "[[]")))
    if not patterns:
        return lambda _: True
    match = re.compile("|".join(patterns)).match
    return lambda name: match(name.casefold()) is not None


@dataclass(frozen=True, slots=True)
class _Content:
    """What to look for in the bytes. ``pattern`` decides; every match also holds one of
    ``literals``, which are much faster to look for."""

    pattern: re.Pattern[bytes]
    longest: int
    literals: tuple[bytes, ...]
    fold: bool  # the literals are for bytes in lower case (A to Z only)

    def within(self, data: bytes) -> bool:
        folded = data.lower() if self.fold else data
        return any(x in folded for x in self.literals) and self.pattern.search(data) is not None


def _literals(forms: list[set[bytes]]) -> list[bytes]:
    """All ways to write the piece of the text that is best to look for first."""
    best: list[bytes] = []
    for start in range(len(forms)):
        ways = [b""]
        for form in forms[start : start + 8]:
            longer = [way + f for way in ways for f in sorted(form)]
            if len(longer) > 4 and ways != [b""]:
                break
            ways = longer
        if not best or min(map(len, ways)) > min(map(len, best)):
            best = ways
    return best


def _content(options: FindOptions) -> _Content | None:
    if options.hex.strip():
        wanted = parse_hex(options.hex)
        return _Content(re.compile(re.escape(wanted)), len(wanted), (wanted,), False)
    if not options.text:
        return None
    fold = not options.match_case
    patterns: list[bytes] = []
    literals: list[bytes] = []
    longest = 0
    for encoding in _ENCODINGS:
        ways: list[set[bytes]] = []
        for char in options.text:
            same = {char, char.lower(), char.upper()} if fold else {char}
            ways.append({way for form in same if (way := _encoded(form, encoding))})
        if not all(ways):
            continue  # this encoding cannot hold the text
        longest = max(longest, sum(max(map(len, way)) for way in ways))
        patterns.append(b"".join(b"(?:" + b"|".join(map(re.escape, w)) + b")" for w in ways))
        literals += _literals([{w.lower() for w in way} if fold else way for way in ways])
    if not patterns:  # lone surrogates only
        raise ValueError("text that no encoding can hold")
    pattern = re.compile(b"|".join(patterns))
    return _Content(pattern, longest, tuple(dict.fromkeys(literals)), fold)


def _encoded(text: str, encoding: str) -> bytes:
    try:
        return text.encode(encoding)
    except UnicodeEncodeError:
        return b""


def check(options: FindOptions) -> None:
    """Raise ``ValueError`` for hex or text that cannot be searched for."""
    _content(options)


class _Stop(Exception):
    pass


class _Search:
    def __init__(
        self,
        options: FindOptions,
        reader: Reader,
        new_folder: Callable[[], Path],
        on_hit: Callable[[Hit], None],
        on_place: Callable[[str], None],
        cancel: threading.Event,
    ) -> None:
        self.options = options
        self.reader = reader
        self.new_folder = new_folder
        self.on_hit = on_hit
        self.on_place = on_place
        self.cancel = cancel
        self.wanted = name_filter(options.names)
        self.content = _content(options)
        self.summary = FindSummary()

    def run(self) -> FindSummary:
        place = self.options.place
        try:
            if place.is_dir():
                self._folder(place)
            else:
                self._archive(str(place), self.options.password, self.options.inside)
        except _Stop:
            self.summary.cancelled = self.cancel.is_set()
        return self.summary

    def _check(self) -> None:
        if self.cancel.is_set():
            raise _Stop

    def _hit(self, hit: Hit) -> None:
        self.summary.hits += 1
        self.on_hit(hit)
        if self.summary.hits >= HIT_LIMIT:
            self.summary.limited = True
            raise _Stop

    def _skip(self, name: str, reason: Skip) -> None:
        self.summary.skipped_count += 1
        if len(self.summary.skipped) < SKIP_LIMIT:
            self.summary.skipped.append((name, reason))

    # On disk

    def _folder(self, top: Path) -> None:
        stack = [os.fspath(top)]
        while stack:
            folder = stack.pop()
            self._check()
            self.on_place(folder)
            try:
                with os.scandir(folder) as found:
                    items = sorted(found, key=lambda e: e.name)
            except OSError:
                self._skip(folder, Skip.UNREADABLE)
                continue
            below = []
            for item in items:
                self._check()
                if item.name.startswith(".") and not self.options.hidden:
                    continue
                try:
                    info = item.stat(follow_symlinks=False)
                except OSError:  # gone since
                    continue
                self.summary.searched += 1
                is_dir = stat.S_ISDIR(info.st_mode)
                if is_dir and self.options.subfolders and item.path not in _SYSTEM:
                    below.append(item.path)
                self._disk_item(item, info, is_dir)
            stack += reversed(below)

    def _disk_item(self, item: os.DirEntry[str], info: os.stat_result, is_dir: bool) -> None:
        regular = stat.S_ISREG(info.st_mode)
        volume = bool(_LATER_VOLUME.search(item.name))
        archive = (
            regular
            and self.options.archives
            and info.st_size > 0
            and not is_document(item.name)
            and (volume or self._opens(item))
        )
        # Text is looked for in what an archive holds, not in its packed bytes.
        raw = regular and not (archive and not self.options.hex.strip())
        if self.wanted(item.name) and (
            self.content is None or (raw and self._holds(item.path, item.path))
        ):
            size = info.st_size if regular else 0
            self._hit(Hit(item.path, "", is_dir, size, info.st_mtime_ns))
        if archive and not volume:
            if _SINGLE.search(item.name):
                # Its one name is known, and starting a program for each takes long.
                name = stem(item.name)
                if not self.wanted(name):
                    return
                if self.content is None:
                    self.summary.searched += 1
                    self._hit(Hit(item.path, name, mtime_ns=info.st_mtime_ns))
                    return
                if self._quickly(item.path, info):
                    return
            self._archive(item.path, None, "")

    def _opens(self, item: os.DirEntry[str]) -> bool:
        """Every program could hide an archive behind it. Reading megabytes of each to
        find out is only worth it for those named like one."""
        try:
            with open(item.path, "rb", buffering=0) as stream:
                program = stream.read(4).startswith(_PROGRAMS)
        except OSError:
            return False  # told when its content is asked for
        if program and not item.name.lower().endswith(_SELF_EXTRACTING):
            return False
        return self.reader.can_open(Path(item.path))

    def _holds(self, path: str, shown: str) -> bool:
        if self.content is None:
            return True
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb", buffering=0) as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return False
                return any(self._matches(iter(partial(stream.read, _CHUNK), b"")))
        except OSError:
            self._skip(shown, Skip.UNREADABLE)
        return False

    def _matches(self, chunks: Iterable[bytes]) -> Iterator[bool]:
        """For each chunk, whether what is looked for ends in it."""
        content = self.content
        if content is None:
            return
        overlap = content.longest - 1
        tail = b""
        for chunk in chunks:
            self._check()
            data = tail + chunk
            yield content.within(data)
            tail = data[-overlap:] if overlap else b""

    def _quickly(self, path: str, info: os.stat_result) -> bool:
        """Search one small packed file without starting a program. False when that
        has to be done after all; nothing has been told then."""
        name = quickread.inner_name(os.path.basename(path))
        if name is None:
            return False
        self._check()
        size, found = 0, False

        def counted() -> Iterator[bytes]:
            nonlocal size
            for chunk in quickread.chunks(path):
                size += len(chunk)
                yield chunk

        try:
            for match in self._matches(counted()):
                found = found or match  # read on: the checksum and the size
        except _Stop:
            raise
        except Exception:  # hostile input: the worker gets it, and tells
            return False
        self.on_place(path)
        self.summary.searched += 1
        if found:
            self._hit(Hit(path, name, size=size, mtime_ns=info.st_mtime_ns))
        return True

    # In archives

    def _archive(self, path: str, password: str | None, inside: str) -> None:
        self._check()
        self.on_place(path)
        try:
            listing = self.reader.list_archive(Path(path), password)
        except ArchiveError as error:
            self._skip(path, _reason(error.kind))
            return
        except Exception:  # hostile input: one odd archive must not end the search
            self._skip(path, Skip.DAMAGED)
            return
        inside = inside.strip("/")
        found = []
        for entry in listing.entries:
            self._check()
            stored = entry.path.strip("/")
            if inside and not stored.startswith(inside + "/"):
                continue
            if not self.options.subfolders and "/" in stored[len(inside) :].lstrip("/"):
                continue
            self.summary.searched += 1
            if self.wanted(PurePosixPath(stored).name or entry.path):
                found.append(entry)
        if self.content is None:
            for entry in found:
                self._hit(_inner_hit(path, entry))
            return
        files = [e for e in found if not e.is_dir and e.link_target is None]
        if any(e.encrypted for e in files) and password is None:
            self._skip(path, Skip.PASSWORD)
            files = [e for e in files if not e.encrypted]
        if files:
            self._contents(path, files, password)

    def _contents(self, path: str, files: list[ArchiveEntry], password: str | None) -> None:
        try:
            folder = self.new_folder()
        except OSError:  # no room, or no right to write
            self._skip(path, Skip.TOO_LARGE)
            return
        try:
            for batch in self._batches(path, files, folder):
                self._check()
                self._unpack_and_look(path, batch, password, folder)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _batches(
        self, path: str, files: list[ArchiveEntry], folder: Path
    ) -> Iterator[list[ArchiveEntry]]:
        """Never more at a time than there is room for."""
        room = min(UNPACK_LIMIT, shutil.disk_usage(folder).free - _KEEP_FREE)
        batch: list[ArchiveEntry] = []
        size = 0
        for entry in files:
            if entry.size > room:
                self._skip(f"{path}/{entry.path}", Skip.TOO_LARGE)
                continue
            if batch and size + entry.size > room:
                yield batch
                batch, size = [], 0
            batch.append(entry)
            size += entry.size
        if batch:
            yield batch

    def _unpack_and_look(
        self, path: str, batch: list[ArchiveEntry], password: str | None, folder: Path
    ) -> None:
        target = folder / "out"
        target.mkdir()
        options = ExtractOptions(
            Path(path),
            target,
            [e.path for e in batch],
            Overwrite.REPLACE,
            password=password,
            restore_linux_metadata=False,
        )
        control = JobControl()
        done = threading.Event()
        full = threading.Event()

        def watch() -> None:
            # A stored size can lie, so the disk itself is watched too.
            while not done.wait(0.1):
                if shutil.disk_usage(folder).free < _KEEP_FREE // 2:
                    full.set()
                if self.cancel.is_set() or full.is_set():
                    control.stop()
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        told = False
        try:
            report = self.reader.extract(options, lambda _: None, control, lambda _: None)
            if not report.ok and not full.is_set():
                self._skip(path, _reason(report.worst))
                told = True
        except ArchiveError as error:
            if not full.is_set() and not self.cancel.is_set():
                self._skip(path, _reason(error.kind))
                told = True
        except Exception:  # as when listing
            self._skip(path, Skip.DAMAGED)
            told = True
        finally:
            done.set()
            watcher.join()
        self._check()
        if full.is_set():
            self._skip(path, Skip.TOO_LARGE)
        else:
            for entry in batch:
                # The engine decides where a strange name ends up; one that is not where
                # its name says is told as not searched. Never a way out of the folder.
                stored = PurePosixPath(entry.path.lstrip("/"))
                shown = f"{path}/{entry.path}"
                if ".." in stored.parts or not (target / stored).is_file():
                    if not told:
                        self._skip(shown, Skip.DAMAGED)
                elif self._holds(str(target / stored), shown):
                    self._hit(_inner_hit(path, entry))
        shutil.rmtree(target, ignore_errors=True)


def _inner_hit(path: str, entry: ArchiveEntry) -> Hit:
    return Hit(path, entry.path, entry.is_dir, entry.size, entry.mtime_ns)


def _reason(kind: ErrorKind | None) -> Skip:
    if kind in (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD):
        return Skip.PASSWORD
    if kind in (ErrorKind.ENGINE_MISSING, ErrorKind.TOOL_MISSING):
        return Skip.PROGRAM_MISSING
    if kind in (ErrorKind.OPEN, ErrorKind.READ):
        return Skip.UNREADABLE
    if kind is ErrorKind.LIMIT:
        return Skip.TOO_LARGE
    return Skip.DAMAGED


def find(
    options: FindOptions,
    reader: Reader,
    new_folder: Callable[[], Path],
    on_hit: Callable[[Hit], None],
    on_place: Callable[[str], None],
    cancel: threading.Event,
) -> FindSummary:
    """The callbacks run in this thread. Raise ``ValueError`` as ``check`` does.

    ``new_folder`` gives an empty private folder for unpacking; it is removed again.
    """
    return _Search(options, reader, new_folder, on_hit, on_place, cancel).run()
