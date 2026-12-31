"""Delete, rename, comment and lock, on a private copy that is checked and swapped in.

The engine reads * and ? in names as wildcards and has no way to escape them. So
the listing of the changed copy must be exactly what was asked for, or nothing
happens.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path

from day41.backends.rar.common import failure
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.rar.member import encode_comment, read_extra, write_extra
from day41.backends.shared import linux
from day41.backends.shared.swap import PrivateCopy, private_copy
from day41.core.metadata import MEMBER_NAME
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import JobControl, ProgressCallback, Report

Lister = Callable[[Path], ArchiveListing]
_SWITCHES = ["-cfg-", "-idc", "-c-", "-y"]


def _key(entry: ArchiveEntry, path: str | None = None) -> tuple[object, ...]:
    path = entry.path if path is None else path
    # The checksum of an encrypted file is salted and changes when it is packed again.
    crc = None if entry.encrypted else entry.crc
    return (path, entry.is_dir, entry.size, crc, entry.encrypted)


def _contents(entries: list[ArchiveEntry]) -> Counter[tuple[object, ...]]:
    return Counter(_key(e) for e in entries if e.path != MEMBER_NAME)


def _below(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + "/")


def _editable(archive: Path, lister: Lister) -> ArchiveListing:
    listing = lister(archive)
    if listing.volume:
        raise ArchiveError(ErrorKind.USAGE, "archives in volumes cannot be changed")
    if listing.locked:
        raise ArchiveError(ErrorKind.LOCKED, "the archive is locked")
    if any("damaged" in warning for warning in listing.warnings):
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the archive is damaged; repair it first")
    return listing


class _Edit:
    def __init__(
        self,
        engine: RarEngine,
        work: PrivateCopy,
        secret: bytes | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> None:
        self.engine, self.work, self.secret = engine, work, secret
        self.progress, self.control = progress, control

    def run(self, command: str, *names: str, switches: tuple[str, ...] = ()) -> None:
        argv = [str(self.engine.path), command, *_SWITCHES, *switches]
        # Never "-p-": where the engine packs again it would be the password "-".
        if self.secret:
            argv.append("-p")
        argv += ["-@", "--", str(self.work.path), *names]
        result, _ = run_engine(argv, self.secret, self.work.stage, self.progress, self.control)
        if result.cancelled or result.exit_code != 0:
            raise failure(result, self.secret)

    def read_member(self, listing: ArchiveListing) -> dict[str, linux.Record] | None:
        if not any(entry.path == MEMBER_NAME for entry in listing.entries):
            return None
        return read_extra(self.engine, self.work.path, self.work.stage, self.secret, self.control)

    def write_extra(self, items: dict[str, linux.Record]) -> None:
        write_extra(self.engine, self.work.path, self.work.stage, items, self.secret, self.control)


def delete(
    engine: RarEngine,
    archive: Path,
    entries: list[str],
    secret: bytes | None,
    lister: Lister,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    listing = _editable(archive, lister)
    present = {entry.path for entry in listing.entries}
    missing = [name for name in entries if name not in present]
    if missing or not entries:
        raise ArchiveError(ErrorKind.NO_FILES, f"not in the archive: {missing}")

    def gone(path: str) -> bool:
        return any(_below(path, name) for name in entries)

    left = [e for e in listing.entries if not gone(e.path) and e.path != MEMBER_NAME]
    if not left:
        raise ArchiveError(
            ErrorKind.USAGE, "nothing would be left; delete the archive itself instead"
        )
    with private_copy(archive, control, free, progress, 200) as work:
        edit = _Edit(engine, work, secret, progress, control)
        records = edit.read_member(listing)
        # A folder takes its contents along.
        roots = [n for n in entries if not any(n != o and _below(n, o) for o in entries)]
        edit.run("d", *roots)
        after = lister(work.path) if work.path.exists() else None
        if after is None or _contents(after.entries) != _contents(left):
            masks = any(set(path) & set("*?") for path in entries)
            raise ArchiveError(
                ErrorKind.WILDCARD if masks else ErrorKind.USAGE,
                "the engine would not delete exactly the chosen items",
            )
        if records is not None:
            edit.write_extra(linux.without(records, roots))
        work.commit(control)
    return Report(files_done=len(listing.entries) - len(after.entries))


def rename(
    engine: RarEngine,
    archive: Path,
    old: str,
    new: str,
    secret: bytes | None,
    lister: Lister,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    listing = _editable(archive, lister)
    if any(part in ("", ".", "..") for part in new.split("/")) or "\0" in new:
        raise ArchiveError(ErrorKind.USAGE, "not a usable name")
    if set(new) & set("*?"):
        raise ArchiveError(ErrorKind.WILDCARD, "the new name contains * or ?")
    if old not in {entry.path for entry in listing.entries}:
        raise ArchiveError(ErrorKind.NO_FILES, f"not in the archive: {old!r}")
    if any(_below(entry.path, new) for entry in listing.entries) or _below(new, old):
        raise ArchiveError(ErrorKind.CREATE, f"the name is taken: {new!r}")
    if MEMBER_NAME in (old, new):
        raise ArchiveError(ErrorKind.USAGE, "that name belongs to Day 41")
    expected = Counter(
        _key(e, new + e.path[len(old) :] if _below(e.path, old) else e.path)
        for e in listing.entries
        if e.path != MEMBER_NAME
    )
    with private_copy(archive, control, free, progress, 200) as work:
        edit = _Edit(engine, work, secret, progress, control)
        records = edit.read_member(listing)
        edit.run("rn", old, new)
        if _contents(lister(work.path).entries) != expected:
            raise ArchiveError(
                ErrorKind.WILDCARD if set(old) & set("*?") else ErrorKind.USAGE,
                "the engine would not rename exactly that item",
            )
        if records is not None:
            edit.write_extra(linux.renamed(records, old, new))
        work.commit(control)
    return Report(files_done=1)


def set_comment(
    engine: RarEngine,
    archive: Path,
    comment: str,
    secret: bytes | None,
    lister: Lister,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    data = encode_comment(comment)
    listing = _editable(archive, lister)
    with private_copy(archive, control, free, progress, 200) as work:
        source = work.stage / "comment"
        source.write_bytes(data)
        _Edit(engine, work, secret, progress, control).run("c", switches=(f"-z{source}",))
        after = lister(work.path)
        if _contents(after.entries) != _contents(listing.entries):
            raise ArchiveError(ErrorKind.FATAL, "the engine changed more than the comment")
        if after.comment.rstrip("\n") != comment.rstrip("\n"):
            raise ArchiveError(ErrorKind.FATAL, "the engine did not store this comment")
        work.commit(control)
    return Report(files_done=1)


def lock(
    engine: RarEngine,
    archive: Path,
    secret: bytes | None,
    lister: Lister,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    _editable(archive, lister)
    with private_copy(archive, control, free, progress) as work:
        _Edit(engine, work, secret, progress, control).run("k")
        if not lister(work.path).locked:
            raise ArchiveError(ErrorKind.FATAL, "the engine did not lock the archive")
        work.commit(control)
    return Report(files_done=1)
