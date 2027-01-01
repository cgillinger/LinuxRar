"""ZIP, TAR and the other formats that libarchive reads (ADR 0011)."""

from __future__ import annotations

import os
import re
import threading
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from day41.backends.base import Capability
from day41.backends.libarchive import create
from day41.backends.libarchive.client import ask, reading
from day41.backends.shared.finish import delete_archive
from day41.backends.shared.rewrite import (
    after_delete,
    after_rename,
    below,
    contents,
    hard_link,
)
from day41.backends.shared.stage import (
    UNPACK_ENTRIES,
    deliver,
    free_space,
    staging,
    unpack_limit,
)
from day41.backends.shared.swap import PrivateCopy, private_copy
from day41.backends.shared.unsupported import NoRecovery
from day41.core import formats, volumes
from day41.core.encodings import NAME_ENCODINGS
from day41.core.formats import Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    ProgressCallback,
    Report,
)

_READ = Capability.LIST | Capability.TEST | Capability.EXTRACT
_CHANGE = Capability.CREATE | Capability.UPDATE | Capability.EDIT
# The TAR formats that can be created can be changed too.
TARS = {
    f.name: f
    for f in (formats.TAR, formats.TAR_GZ, formats.TAR_BZ2, formats.TAR_XZ, formats.TAR_ZST)
}
_MAGIC = (
    b"PK\x03\x04",
    b"PK\x05\x06",  # an empty ZIP
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\0",
    b"\x28\xb5\x2f\xfd",
    b"\x04\x22\x4d\x18",
    b"LZIP",
    b"\x1f\x9d",
    b"MSCF\0\0\0\0",
    b"!<arch>\n",
    b"\xed\xab\xee\xdb",
    b"xar!",
    b"070701",
    b"070702",
    b"070707",
    b"\xc7\x71",
)
_LZH = re.compile(rb"-l[hz][0-9a-z]-")


def _is_tar(head: bytes) -> bool:
    """By the checksum of the first header, which also the oldest TAR files have."""
    if len(head) < 512:
        return False
    try:
        stated = int(head[148:156].strip(b" \0") or b"-", 8)
    except ValueError:
        return False
    return stated == sum(head[:148]) + 8 * 32 + sum(head[156:512])


def recognised(archive: Path) -> bool:
    try:
        if not archive.is_file():
            return False
        with archive.open("rb") as stream:
            head = stream.read(512)
            if head.startswith(_MAGIC) or _LZH.match(head[2:7]) or _is_tar(head):
                return True
            if head.startswith(b"\x5d\0\0") and archive.suffix.lower() in (".lzma", ".tlz"):
                return True
            stream.seek(32769)
            return stream.read(5) == b"CD001"
    except OSError:
        return False


def _shown(entry: list[Any]) -> ArchiveEntry:
    path, is_dir, size, mtime, attributes, encrypted, link, packed, crc = entry
    return ArchiveEntry(path, is_dir, size, packed, mtime, crc, attributes, encrypted, link)


class LibarchiveBackend(NoRecovery):
    reads_rar4 = True  # for the router, when a code page is chosen (ADR 0013)

    def __init__(self, space: Callable[[Path], int] = free_space) -> None:
        self._free_space = space

    @property
    def capabilities(self) -> Capability:
        return _READ | _CHANGE | Capability.COMMENT

    def abilities(self, format_name: str) -> Capability:
        if format_name == formats.ZIP.name:
            return _READ | _CHANGE | Capability.COMMENT
        return _READ | _CHANGE if format_name in TARS else _READ

    @property
    def creatable(self) -> tuple[Format, ...]:
        return tuple(f for f in formats.CREATABLE if f not in (formats.RAR, formats.SEVEN_ZIP))

    def can_open(self, archive: Path) -> bool:
        return recognised(archive)

    def list_archive(
        self,
        archive: Path,
        password: str | None = None,
        *,
        cancel: threading.Event | None = None,
        name_encoding: str = "",
    ) -> ArchiveListing:
        path = _existing(archive)
        request = _request("list", path, password) | _reading_names(path, name_encoding)
        answer = ask(request, reading(path), cancel=cancel)
        return ArchiveListing(
            archive=archive,
            format_name=answer.end["format"],
            entries=[_shown(entry) for entry in answer.entries],
            comment=answer.end["comment"],
            warnings=answer.end["warnings"],
            damaged=any(w.startswith("the archive is damaged") for w in answer.end["warnings"]),
            name_encoding=name_encoding,
            names_not_utf8=answer.end["foreign"],
        )

    def test(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        path = _existing(archive)
        request = _request("test", path, password)
        return ask(request, reading(path), progress=progress, control=control).report()

    def extract(
        self,
        options: ExtractOptions,
        progress: ProgressCallback,
        control: JobControl,
        on_conflict: ConflictCallback,
    ) -> Report:
        path = _existing(options.archive)
        request = _request("extract", path, options.password)
        request |= {
            "names": options.entries,
            "broken": options.keep_broken,
            "times": options.restore_mtime,
        } | _reading_names(path, options.name_encoding)
        with staging(options) as (stage, destination):
            request["limit_bytes"] = unpack_limit(self._free_space(stage))
            request["limit_entries"] = UNPACK_ENTRIES
            outcome = ask(
                request, reading(path), [str(stage)], cwd=stage, progress=progress, control=control
            ).report()
            outcome.files_done = 0  # counted as they are put in place
            deliver(stage, destination, options, on_conflict, outcome, control)
            if options.delete_archive:
                listing = self.list_archive(
                    path,
                    options.password,
                    cancel=control.cancel,
                    name_encoding=options.name_encoding,
                )
                delete_archive(options, path, listing, outcome)
        return outcome

    def create(
        self, options: CreateOptions, progress: ProgressCallback, control: JobControl
    ) -> Report:
        return create.create(self, options, progress, control, self._free_space)

    # Editing ZIP and TAR. A new archive is made beside the old one and swapped in.

    def _edit(
        self,
        archive: Path,
        password: str | None,
        change: dict[str, Any],
        expected: Callable[[list[ArchiveEntry]], list[ArchiveEntry]],
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        path = _existing(archive)
        before = editable(self, path, password, control)
        wanted = expected(before.entries)
        kind = TARS.get(before.format_name)
        if kind is not None:
            check_links(wanted, change.get("drop", []))
        with private_copy(path, control, self._free_space, progress, copy=False) as work:
            if kind is None:
                rebuild(work, change, progress, control)
                verify(self, work.path, password, wanted, control)
            else:
                # At the default level of each compression.
                rewrite(work, create.packing(kind, 3) | change, progress, control)
                made = self.list_archive(work.path, cancel=control.cancel)
                if made.warnings or contents(made.entries) != contents(wanted):
                    raise ArchiveError(
                        ErrorKind.BAD_ARCHIVE, "the changed archive was not as expected"
                    )
                check_test(self, work.path, progress, control)
            work.commit(control)
        return Report(files_done=abs(len(before.entries) - len(wanted)) or 1)

    def delete(
        self,
        archive: Path,
        entries: list[str],
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        def left(present: list[ArchiveEntry]) -> list[ArchiveEntry]:
            return after_delete(present, entries)

        return self._edit(archive, password, {"drop": entries}, left, progress, control)

    def rename(
        self,
        archive: Path,
        old: str,
        new: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        def renamed(present: list[ArchiveEntry]) -> list[ArchiveEntry]:
            return after_rename(present, old, new)

        return self._edit(archive, password, {"rename": [old, new]}, renamed, progress, control)

    def set_comment(
        self,
        archive: Path,
        comment: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        listing = editable(self, _existing(archive), password, control)
        if listing.format_name in TARS:
            raise ArchiveError(ErrorKind.USAGE, "TAR archives have no comment")
        return self._edit(archive, password, {"comment": comment}, list, progress, control)


def _request(job: str, path: Path, password: str | None) -> dict[str, Any]:
    single = formats.stem(path.name)
    if single == path.name or not single.strip("."):
        single = f"{path.name}.unpacked"
    return {"do": job, "archive": str(path), "password": password, "single": single}


def _reading_names(path: Path, encoding: str) -> dict[str, Any]:
    if not encoding:
        return {}
    if encoding not in NAME_ENCODINGS:
        raise ArchiveError(ErrorKind.USAGE, f"not a known code page: {encoding!r}")
    return {"encoding": encoding, "rar4": volumes.is_rar4(path)}


def _existing(archive: Path) -> Path:
    path = Path(os.path.abspath(archive))
    try:
        with path.open("rb"):
            pass
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
    return path


def editable(
    backend: LibarchiveBackend, path: Path, password: str | None, control: JobControl
) -> ArchiveListing:
    with path.open("rb") as stream:
        is_zip = stream.read(2) == b"PK"
    listing = backend.list_archive(path, password, cancel=control.cancel)
    if not is_zip and listing.format_name not in TARS:
        raise ArchiveError(ErrorKind.USAGE, f"{listing.format_name} archives cannot be changed")
    if listing.damaged:
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the archive is damaged")
    return listing


def check_links(kept: list[ArchiveEntry], drop: list[str]) -> None:
    """A hard link holds no data of its own, and must come after what it leads to."""
    for entry in kept:
        target = hard_link(entry)
        if target is not None and any(below(target, name) for name in drop):
            raise ArchiveError(
                ErrorKind.USAGE,
                f"{entry.path} is a hard link to {target}, which would be removed",
            )


def check_test(
    backend: LibarchiveBackend, made: Path, progress: ProgressCallback, control: JobControl
) -> None:
    tested = backend.test(made, None, progress, control)
    if not tested.ok:
        raise ArchiveError(tested.worst or ErrorKind.CHECKSUM, "\n".join(tested.problems))


def rewrite(
    work: PrivateCopy,
    change: dict[str, Any],
    progress: ProgressCallback,
    control: JobControl,
    more: tuple[str, ...] = (),
) -> Report:
    """``more`` is what else may be read, for files that are added."""
    request = {"do": "rewrite", "archive": str(work.original), "out": str(work.path), **change}
    read = (*reading(work.original), str(work.stage), *more)
    return ask(
        request, read, [str(work.stage)], cwd=work.stage, progress=progress, control=control
    ).report()


def rebuild(
    work: PrivateCopy, change: dict[str, Any], progress: ProgressCallback, control: JobControl
) -> None:
    request = {"do": "change", "archive": str(work.original), "out": str(work.path), **change}
    read = (*reading(work.original), str(work.stage))
    ask(request, read, [str(work.stage)], cwd=work.stage, progress=progress, control=control)


def _contents(entries: list[ArchiveEntry]) -> Counter[tuple[object, ...]]:
    return Counter((e.path, e.is_dir, e.size, e.crc, e.encrypted) for e in entries)


def verify(
    backend: LibarchiveBackend,
    made: Path,
    password: str | None,
    wanted: list[ArchiveEntry],
    control: JobControl,
) -> None:
    """The new archive must hold exactly what was asked for, or nothing happens."""
    listing = backend.list_archive(made, password, cancel=control.cancel)
    if listing.warnings or _contents(listing.entries) != _contents(wanted):
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the changed archive was not as expected")
