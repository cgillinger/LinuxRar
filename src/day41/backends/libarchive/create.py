"""Create ZIP and TAR archives, and add to ZIP archives."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from day41.backends.libarchive.client import Answer, ask
from day41.backends.shared.after import Snapshot, snapshot
from day41.backends.shared.choose import choose
from day41.backends.shared.files import rename_new
from day41.backends.shared.finish import delete_sources
from day41.backends.shared.rewrite import below, contents
from day41.backends.shared.sources import find_sources, shown, stored_as
from day41.backends.shared.swap import new_folder, private_copy
from day41.core import formats
from day41.core.formats import Choice, Format
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    JobControl,
    ProgressCallback,
    Report,
    UpdateMode,
)
from day41.process.landlock import SYSTEM_PATHS

if TYPE_CHECKING:
    from day41.backends.libarchive.backend import LibarchiveBackend

_SECOND = 1_000_000_000
# The filter, and its level for each of WinRAR's six methods.
_FILTERS = {
    formats.TAR: ("", ()),
    formats.TAR_GZ: ("gzip", (1, 1, 3, 6, 8, 9)),
    formats.TAR_BZ2: ("bzip2", (1, 1, 3, 9, 9, 9)),
    formats.TAR_XZ: ("xz", (0, 1, 3, 6, 7, 9)),
    formats.TAR_ZST: ("zstd", (1, 1, 2, 3, 9, 19)),
}
_DEFLATE = (0, 1, 3, 6, 8, 9)


def packing(kind: Format, level: int) -> dict[str, Any]:
    if kind is formats.ZIP:
        option = f"zip:compression-level={_DEFLATE[level]}" if level else "zip:compression=store"
        return {"format": "zip", "options": [option]}
    name, levels = _FILTERS[kind]
    options = [f"{name}:compression-level={levels[level]}"] if name else []
    if name in ("xz", "zstd"):
        options.append(f"{name}:threads={os.cpu_count() or 1}")
    return {"format": "tar", "filter": name, "options": options}


def create(
    backend: LibarchiveBackend,
    options: CreateOptions,
    progress: ProgressCallback,
    control: JobControl,
    free: Callable[[Path], int],
) -> Report:
    from day41.backends.libarchive.backend import (
        TARS,
        check_links,
        check_test,
        editable,
        rebuild,
        rewrite,
        verify,
    )

    target = Path(os.path.abspath(options.archive))
    existing = os.path.lexists(target)
    kind = formats.by_name(options.archive.name)
    listing = None
    if existing:
        # What it holds decides, not its name: a .cbz or .jar is a ZIP.
        listing = editable(backend, target, options.password, control)
        kind = TARS.get(listing.format_name, formats.ZIP)
    if kind is None or kind not in backend.creatable:
        raise ArchiveError(ErrorKind.USAGE, f"not a format to create: {options.archive.name}")
    if options.password and not kind.choices & Choice.PASSWORD:
        raise ArchiveError(ErrorKind.USAGE, f"{kind.name} has no encryption")
    if options.encrypt_names or options.volume_bytes:
        raise ArchiveError(ErrorKind.USAGE, f"{kind.name} cannot do that")
    if existing and not kind.choices & Choice.UPDATE:
        raise ArchiveError(ErrorKind.CREATE, f"already exists: {target}")
    if existing and options.update_mode is UpdateMode.ASK:
        raise ArchiveError(ErrorKind.USAGE, "what to replace has not been decided")
    sources = find_sources(options)
    old = None if listing is None else listing.entries
    try:
        chosen = choose(options, sources, old)
        before: Snapshot = {}
        if options.after is not AfterArchiving.KEEP:
            before = snapshot(sources.items)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename}") from error
    if not chosen.items and not chosen.drop:
        if existing and options.update_mode in (UpdateMode.SYNCHRONIZE, UpdateMode.SKIP_EXISTING):
            return Report()
        raise ArchiveError(ErrorKind.NO_FILES, "nothing to add")

    def pack(stage: Path, out: Path) -> Answer:
        request = packing(kind, options.level) | {
            "do": "create",
            "out": str(out),
            "items": chosen.items,
            "password": options.password,
            "follow": options.follow_symlinks,
            "total": chosen.size,
        }
        return ask(request, ["/"], [str(stage)], cwd=stage, progress=progress, control=control)

    def check(made: Path) -> None:
        if options.test_after or options.after is not AfterArchiving.KEEP:
            tested = backend.test(made, options.password, progress, control)
            if not tested.ok:
                raise ArchiveError(tested.worst or ErrorKind.CHECKSUM, "\n".join(tested.problems))

    outcome = Report()
    if existing and kind is not formats.ZIP:
        with private_copy(target, control, free, progress, copy=False) as work:
            drop = set(chosen.drop)
            kept = [e for e in old or [] if not any(below(e.path, name) for name in drop)]
            if not kept and not chosen.items:
                raise ArchiveError(ErrorKind.NO_FILES, "this would empty the archive")
            check_links(kept, chosen.drop)
            request = packing(kind, options.level) | {
                "drop": chosen.drop,
                "items": chosen.items,
                "follow": options.follow_symlinks,
                "total": chosen.size,
            }
            report = rewrite(work, request, progress, control, ("/",))
            outcome = Report(files_done=sum(not os.path.isdir(p) for p, _ in chosen.items))
            outcome.problems, outcome.worst = report.problems, report.worst
            after = backend.list_archive(work.path, cancel=control.cancel)
            added = {name for _, name in chosen.items}
            now = {e.path for e in after.entries}
            # With a problem, a file that could not be read is missing.
            short = not report.problems and (
                len(after.entries) != len(kept) + len(chosen.items) or not added <= now
            )
            if after.warnings or contents(kept) - contents(after.entries) or short:
                raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the changed archive was not as expected")
            check_test(backend, work.path, progress, control)
            work.commit(control)
    elif existing:
        with private_copy(target, control, free, progress, copy=False) as work:
            change: dict[str, Any] = {"drop": chosen.drop}
            wanted = [e for e in old or [] if e.path not in set(chosen.drop)]
            if chosen.items:
                extra = work.stage / "new.zip"
                outcome = pack(work.stage, extra).report()
                change["more"] = str(extra)
                wanted += backend.list_archive(extra, options.password).entries
            if options.comment is not None:
                change["comment"] = options.comment
            if not wanted:
                raise ArchiveError(ErrorKind.NO_FILES, "this would empty the archive")
            rebuild(work, change, progress, control)
            verify(backend, work.path, options.password, wanted, control)
            check(work.path)
            work.commit(control)
    else:
        with new_folder(target) as stage:
            made = stage / f"new{kind.suffix}"
            outcome = pack(stage, made).report()
            if options.comment and kind.choices & Choice.COMMENT:
                plain, made = made, stage / "out.zip"
                request = {"do": "change", "archive": str(plain), "out": str(made)}
                request["comment"] = options.comment
                ask(request, [*SYSTEM_PATHS, str(stage)], [str(stage)], cwd=stage, control=control)
            check(made)
            if control.cancel.is_set():
                raise ArchiveError(ErrorKind.CANCELLED)
            try:
                os.chmod(made, 0o666 & ~_umask())
                rename_new(made, target)
            except OSError as error:
                raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target}") from error
    if chosen.problems:
        outcome.problems += chosen.problems[:50]
        outcome.worst = outcome.worst or ErrorKind.WARNING
    if sources.special:
        outcome.problems += [
            f"not archived, a pipe, socket or device: {shown(path)}" for path in sources.special
        ]
        outcome.worst = outcome.worst or ErrorKind.WARNING
    if options.after is not AfterArchiving.KEEP:
        stored = {
            item: stored_as(item, sources.base, options.path_mode, options.into) for item in before
        }
        listing = backend.list_archive(target, options.password, cancel=control.cancel)
        precision = _SECOND if kind is formats.ZIP else 1
        try:
            delete_sources(options, before, stored, listing, outcome, precision)
        except OSError as error:
            raise ArchiveError(ErrorKind.DELETE, f"{error.strerror}: {error.filename}") from error
    return outcome


def _umask() -> int:
    """Read from the kernel: setting it to read it would affect other threads."""
    try:
        with open("/proc/self/status") as stream:
            line = next(line for line in stream if line.startswith("Umask:"))
        return stat.S_IMODE(int(line.split()[1], 8))
    except (OSError, StopIteration):
        return 0o077
