"""Delete, rename and add in a 7z archive, on a private copy (ADR 0011).

The changed copy is listed and compared with what was asked for, and tested by 7z,
before it replaces the original.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from day41.backends.sevenzip.backend import (
    _LEVELS,
    _PROBLEMS,
    _TROUBLE,
    SevenZipBackend,
    _failure,
)
from day41.backends.shared.after import Snapshot, snapshot
from day41.backends.shared.choose import Chosen, choose
from day41.backends.shared.finish import delete_sources
from day41.backends.shared.rewrite import (
    after_delete,
    after_rename,
    below,
    contents,
    mirror,
)
from day41.backends.shared.sources import Sources, find_sources, shown, stored_as
from day41.backends.shared.swap import PrivateCopy, private_copy
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    JobControl,
    PathMode,
    ProgressCallback,
    Report,
    UpdateMode,
)

Free = Callable[[Path], int]
_SWITCHES = ["-y", "-spd", "-sccUTF-8", "-scsUTF-8", "-bsp1"]


def _editable(
    backend: SevenZipBackend, path: Path, password: str | None, control: JobControl
) -> tuple[ArchiveListing, bool]:
    """The listing, and whether the names are encrypted."""
    listing = backend.list_archive(path, password, cancel=control.cancel)
    if listing.format_name != "7z" or listing.volume:
        raise ArchiveError(ErrorKind.USAGE, "only a 7z archive in one file can be changed")
    if listing.damaged:
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the archive is damaged")
    return listing, password is not None and _hidden(backend, path, control)


def _hidden(backend: SevenZipBackend, path: Path, control: JobControl) -> bool:
    try:
        backend.list_archive(path, cancel=control.cancel)
    except ArchiveError as error:
        if error.kind is ErrorKind.PASSWORD_REQUIRED:
            return True
        raise
    return False


def _listed(work: PrivateCopy, names: list[str]) -> str:
    """The switch that names them: a list file has no limit on their number."""
    if any("\n" in name or "\r" in name or '"' in name for name in names):
        raise ArchiveError(ErrorKind.ENCODING, "7z cannot be given a name with a line break")
    listed = work.stage / "names"
    listed.write_bytes("\n".join(names).encode("utf-8", "surrogateescape"))
    return f"-i@{listed}"


def _run(
    backend: SevenZipBackend,
    work: PrivateCopy,
    arguments: list[str],
    password: str | None,
    progress: ProgressCallback,
    control: JobControl,
    cwd: Path | None = None,
    allowed: tuple[int, ...] = (0,),
    read: str | None = None,
) -> tuple[int, str]:
    # The password is asked for up to three times: to open, and twice to encrypt.
    result, text = backend._run(
        arguments,
        password,
        [read or str(work.stage)],
        [str(work.stage)],
        cwd or work.stage,
        progress,
        control,
        repeat=3,
    )
    if result.cancelled or result.exit_code not in allowed:
        raise _failure(result, text, password)
    return result.exit_code, text


def _check(
    backend: SevenZipBackend,
    work: PrivateCopy,
    password: str | None,
    hidden: bool,
    progress: ProgressCallback,
    control: JobControl,
    right: Callable[[list[ArchiveEntry]], bool],
) -> None:
    after = backend.list_archive(work.path, password, cancel=control.cancel)
    if after.warnings or not right(after.entries):
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the changed archive was not as expected")
    if hidden and not _hidden(backend, work.path, control):
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the names would no longer be encrypted")
    tested = backend.test(work.path, password, progress, control)
    if not tested.ok:
        raise ArchiveError(tested.worst or ErrorKind.CHECKSUM, "\n".join(tested.problems))


def _change(
    backend: SevenZipBackend,
    path: Path,
    password: str | None,
    hidden: bool,
    free: Free,
    wanted: list[ArchiveEntry],
    command: str,
    arguments: Callable[[PrivateCopy], list[str]],
    progress: ProgressCallback,
    control: JobControl,
) -> None:
    with private_copy(path, control, free, progress, 200, name="copy.7z") as work:
        _run(backend, work, [command, *_SWITCHES, *arguments(work)], password, progress, control)

        def right(entries: list[ArchiveEntry]) -> bool:
            return contents(entries) == contents(wanted)

        _check(backend, work, password, hidden, progress, control, right)
        work.commit(control)


def delete(
    backend: SevenZipBackend,
    archive: Path,
    entries: list[str],
    password: str | None,
    free: Free,
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    path = Path(os.path.abspath(archive))
    listing, hidden = _editable(backend, path, password, control)
    wanted = after_delete(listing.entries, entries)
    roots = [n for n in entries if not any(n != o and below(n, o) for o in entries)]

    def arguments(work: PrivateCopy) -> list[str]:
        return [_listed(work, roots), "--", str(work.path)]

    _change(backend, path, password, hidden, free, wanted, "d", arguments, progress, control)
    return Report(files_done=len(listing.entries) - len(wanted))


def rename(
    backend: SevenZipBackend,
    archive: Path,
    old: str,
    new: str,
    password: str | None,
    free: Free,
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    path = Path(os.path.abspath(archive))
    listing, hidden = _editable(backend, path, password, control)
    wanted = after_rename(listing.entries, old, new)

    def arguments(work: PrivateCopy) -> list[str]:
        return ["--", str(work.path), old, new]

    _change(backend, path, password, hidden, free, wanted, "rn", arguments, progress, control)
    return Report(files_done=1)


def add(
    backend: SevenZipBackend,
    options: CreateOptions,
    free: Free,
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    """Into an archive that exists. Stored files of the same name are replaced, as the
    update mode says; new files are encrypted only if a password was given."""
    target = Path(os.path.abspath(options.archive))
    if options.volume_bytes:
        raise ArchiveError(ErrorKind.USAGE, "7z cannot do that here")
    if options.update_mode is UpdateMode.ASK:
        raise ArchiveError(ErrorKind.USAGE, "what to replace has not been decided")
    sources = find_sources(options)
    password = options.password
    listing, hidden = _editable(backend, target, password, control)
    try:
        chosen = choose(options, sources, listing.entries)
        before: Snapshot = {}
        if options.after is not AfterArchiving.KEEP:
            before = snapshot(sources.items)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename}") from error
    if not chosen.items and not chosen.drop:
        if options.update_mode in (UpdateMode.SYNCHRONIZE, UpdateMode.SKIP_EXISTING):
            return Report()
        raise ArchiveError(ErrorKind.NO_FILES, "nothing to add")
    outcome = Report(files_done=sum(not os.path.isdir(p) for p, _ in chosen.items))
    encrypt_names = hidden or (password is not None and options.encrypt_names)

    # Whole sources can be named where they are; otherwise they are copied first.
    chosen_paths = {p for p, _ in chosen.items}
    whole = (
        not options.into
        and options.path_mode is not PathMode.NONE
        and options.members is None
        and not chosen.filtered
        and not sources.special
        and all(p in chosen_paths or _is_folder(p) for p in sources.items)
    )
    drop = set(chosen.drop)
    added = {name for _, name in chosen.items}
    if whole:
        added |= {stored_as(p, sources.base, options.path_mode) for p in sources.items}
    kept = [e for e in listing.entries if e.path not in added and not _among(e.path, drop)]
    if not kept and not chosen.items:
        raise ArchiveError(ErrorKind.NO_FILES, "this would empty the archive")

    with private_copy(target, control, free, progress, 200, name="copy.7z") as work:
        # "a" replaces files by itself; only what does not come back is deleted first.
        replaced = {name for path, name in chosen.items if not _is_folder(path)}
        gone = [name for name in chosen.drop if name not in replaced]
        if gone:
            arguments = ["d", *_SWITCHES, _listed(work, gone), "--", str(work.path)]
            _run(backend, work, arguments, password, progress, control)
        if chosen.items:
            code, text = _pack(
                backend, work, options, sources, chosen, whole, encrypt_names, progress, control
            )
            if code == 1:
                outcome.problems = [line for line in _TROUBLE.findall(text) if line][:_PROBLEMS]
                outcome.worst = ErrorKind.WARNING

        def right(entries: list[ArchiveEntry]) -> bool:
            now = {entry.path: entry for entry in entries}
            is_folder = os.path.isdir if options.follow_symlinks else _is_folder
            folders = {name for path, name in chosen.items if is_folder(path)}
            extra = contents(entries) - contents(kept)
            return (
                not contents(kept) - contents(entries)
                and all(
                    key[0] in added or any(below(str(key[0]), folder) for folder in folders)
                    for key in extra
                )
                # With a warning, a file that could not be read is missing.
                and (outcome.worst is not None or all(name in now for _, name in chosen.items))
            )

        _check(backend, work, password, encrypt_names, progress, control, right)
        work.commit(control)

    outcome.problems += chosen.problems[:_PROBLEMS]
    if sources.special:
        outcome.problems += [
            f"not archived, a pipe, socket or device: {shown(path)}" for path in sources.special
        ]
    if chosen.problems or sources.special:
        outcome.worst = outcome.worst or ErrorKind.WARNING
    if options.after is not AfterArchiving.KEEP:
        stored = {
            item: stored_as(item, sources.base, options.path_mode, options.into) for item in before
        }
        now = backend.list_archive(target, password, cancel=control.cancel)
        try:
            delete_sources(options, before, stored, now, outcome, 1000)
        except OSError as error:
            raise ArchiveError(ErrorKind.DELETE, f"{error.strerror}: {error.filename}") from error
    return outcome


def _pack(
    backend: SevenZipBackend,
    work: PrivateCopy,
    options: CreateOptions,
    sources: Sources,
    chosen: Chosen,
    whole: bool,
    encrypt_names: bool,
    progress: ProgressCallback,
    control: JobControl,
) -> tuple[int, str]:
    arguments = ["a", "-t7z", *_SWITCHES]
    arguments += [f"-mx={_LEVELS[options.level]}", f"-ms={'on' if options.solid else 'off'}"]
    if not options.follow_symlinks:
        arguments.append("-snl")
    if options.threads:
        arguments.append(f"-mmt={options.threads}")
    if options.password:
        arguments.append("-p")
    if encrypt_names:
        arguments.append("-mhe=on")
    if whole:
        base = "/" if options.path_mode is PathMode.FULL else sources.base
        names = [os.path.relpath(os.path.join(sources.base, n), base) for n in sources.names]
        cwd, read = Path(base), "/"
    else:
        cwd, read = work.stage / "tree", str(work.stage)
        try:
            cwd.mkdir()
            names = mirror(chosen.items, cwd, options.follow_symlinks)
        except OSError as error:
            raise ArchiveError(ErrorKind.READ, f"{error.strerror}: {error.filename}") from error
    arguments += [_listed(work, names), "--", str(work.path)]
    return _run(backend, work, arguments, options.password, progress, control, cwd, (0, 1), read)


def _among(path: str, names: set[str]) -> bool:
    return any(below(path, name) for name in names)


def _is_folder(path: str) -> bool:
    return os.path.isdir(path) and not os.path.islink(path)
