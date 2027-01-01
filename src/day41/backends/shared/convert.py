"""Convert one archive: unpack to a private folder, pack again, test, deliver.

The new archive is made and tested inside the staging folder, which is beside the
place it is delivered to, so a cancelled or failed job leaves nothing behind.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from day41.backends.base import ArchiveBackend
from day41.backends.shared.after import identity
from day41.backends.shared.files import rename_new
from day41.backends.shared.stage import staging, stored_name
from day41.core.convert import RECOVERY_PERCENT, Converted, ConvertOptions, names
from day41.core.formats import RAR, Choice
from day41.core.metadata import MEMBER_NAME
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    Overwrite,
    ProgressCallback,
    Report,
)


def convert(
    backend: ArchiveBackend,
    source: Path,
    originals: list[Path],
    options: ConvertOptions,
    password: str | None,
    progress: ProgressCallback,
    control: JobControl,
    on_conflict: ConflictCallback,
    name_encoding: str = "",
    *,
    trash: Callable[[list[Path]], list[str]],
) -> Converted:
    """Blocking. ``originals`` are the files of ``source``, which may be a volume set.

    Raises ``ArchiveError``; PASSWORD_REQUIRED when the source needs one."""

    def cancelled() -> None:
        if control.cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)

    cancelled()
    try:
        before = {path: identity(os.lstat(path)) for path in originals}
        size_before = sum(os.stat(path).st_size for path in originals)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename}") from error
    listing = backend.list_archive(source, password, name_encoding=name_encoding)
    encrypted = listing.headers_encrypted or any(e.encrypted for e in listing.entries)
    if password is None and encrypted:
        raise ArchiveError(ErrorKind.PASSWORD_REQUIRED)
    cancelled()

    folder = options.folder or source.parent
    beside = ExtractOptions(source, folder)
    with staging(beside) as (stage, folder):
        files = stage / "files"
        unpacked = backend.extract(
            ExtractOptions(
                source,
                files,
                password=password,
                overwrite=Overwrite.REPLACE,
                name_encoding=name_encoding,
            ),
            progress,
            control,
            on_conflict,
        )
        _require_complete(unpacked)
        cancelled()

        keeps = options.target == RAR
        stored = any(e.path == MEMBER_NAME for e in listing.entries)
        comment = None
        if listing.comment and options.target.choices & Choice.COMMENT:
            comment = listing.comment
        made = stage / next(names(source, options.target))
        try:
            sources = sorted(files.iterdir()) if files.is_dir() else []
        except OSError as error:
            raise ArchiveError(ErrorKind.READ, f"{error.strerror}: {error.filename}") from error
        create = CreateOptions(
            made,
            sources,
            level=options.level,
            solid=options.solid and bool(options.target.choices & Choice.SOLID),
            recovery_percent=RECOVERY_PERCENT if options.recovery and keeps else None,
            comment=comment,
            # A member that could not be applied is still there, as a file of that name.
            keep_linux_metadata=keeps and stored and not os.path.lexists(files / MEMBER_NAME),
        )
        packed = backend.create(create, progress, control)
        _require_complete(packed)
        cancelled()
        tested = backend.test(made, None, progress, control)
        if not tested.ok:
            raise ArchiveError(tested.worst or ErrorKind.CHECKSUM, "\n".join(tested.problems))
        after = backend.list_archive(made)
        problems = unpacked.problems + packed.problems + _differences(listing, after)
        cancelled()

        target = _deliver(made, folder, source, options)
        done = Converted(
            source,
            target,
            size_before,
            os.stat(target).st_size,
            comment_dropped=bool(listing.comment) and comment is None,
            metadata_dropped=stored and not keeps,
            unencrypted=encrypted,
            problems=problems,
        )
    if options.trash_original:
        if not (done.problems or done.lossy or control.cancel.is_set()):
            _trash(originals, before, done, trash)
        done.kept = not done.trashed
    return done


def _require_complete(report: Report) -> None:
    """A new archive that lacks files is not delivered."""
    if report.files_skipped or report.worst not in (None, ErrorKind.WARNING):
        raise ArchiveError(report.worst or ErrorKind.WARNING, "\n".join(report.problems))


def _differences(source: ArchiveListing, made: ArchiveListing) -> list[str]:
    """What the source lists and the new archive does not hold."""

    def sizes(listing: ArchiveListing) -> dict[str, int | None]:
        return {
            stored_name(e.path): None if e.is_dir or e.link_target is not None else e.size
            for e in listing.entries
            if e.path != MEMBER_NAME
        }

    wanted, found = sizes(source), sizes(made)
    problems = []
    if source.damaged:
        problems.append("the source is damaged; its list may be incomplete")
    stored = [e for e in source.entries if e.path != MEMBER_NAME]
    if len(stored) != len(wanted):
        problems.append("the source holds some names more than once; one of each was kept")
    problems += [
        f"not as in the source: {name}"
        for name, size in wanted.items()
        if name and (name not in found or (size is not None and found[name] != size))
    ]
    return problems


def _deliver(made: Path, folder: Path, source: Path, options: ConvertOptions) -> Path:
    for name in names(source, options.target):
        target = folder / name
        try:
            rename_new(made, target)
            return target
        except FileExistsError:
            continue
        except OSError as error:
            raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target}") from error
    raise AssertionError("unreachable")  # names() does not end


def _trash(
    originals: list[Path],
    before: dict[Path, tuple[int, int, int, int, int]],
    done: Converted,
    trash: Callable[[list[Path]], list[str]],
) -> None:
    try:
        if any(identity(os.lstat(path)) != before[path] for path in originals):
            done.problems.append("the original changed meanwhile and was kept")
            return
    except OSError as error:
        done.problems.append(f"the original was kept: {error.strerror}: {error.filename}")
        return
    failed = trash(originals)
    done.problems += failed
    done.trashed = not failed
