"""Which of the sources go into an archive, for engines that are told every file."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

from day41.backends.shared.sources import Sources, stored_as
from day41.core.models import ArchiveEntry, ArchiveError, ErrorKind
from day41.core.operations import CreateOptions, PathMode, UpdateMode

_SECOND = 1_000_000_000


@dataclass(slots=True)
class Chosen:
    items: list[tuple[str, str]] = field(default_factory=list)  # path, stored name
    drop: list[str] = field(default_factory=list)  # leaves the old archive
    problems: list[str] = field(default_factory=list)
    filtered: bool = False  # something below the sources was left out
    size: int = 0


def _excluded(path: str, base: str, masks: list[str]) -> bool:
    inside = os.path.relpath(path, base)
    parts = inside.split(os.sep)
    # A mask for a folder takes everything in it along.
    heads = ["/".join(parts[: n + 1]) for n in range(len(parts))]
    return any(
        fnmatchcase(part, mask) or fnmatchcase(head, mask.rstrip("/"))
        for mask in masks
        for part, head in zip(parts, heads, strict=True)
    )


def choose(
    options: CreateOptions, sources: Sources, old: list[ArchiveEntry] | None = None
) -> Chosen:
    """``old`` is what an archive that is added to holds."""
    if "\0" in options.into or ".." in options.into.split("/"):
        raise ArchiveError(ErrorKind.USAGE, "not a folder inside an archive")
    present = {entry.path: entry for entry in old or []}
    chosen = Chosen()
    target = os.path.realpath(options.archive)
    names: set[str] = set()
    offered: set[str] = set()
    mode = options.update_mode
    only = None if options.members is None else set(options.members)
    for path in sources.items:
        if only is not None and path not in only:
            continue
        info = os.stat(path) if options.follow_symlinks else os.lstat(path)
        folder = stat.S_ISDIR(info.st_mode)
        if not os.path.islink(path) and os.path.realpath(path) == target:
            chosen.filtered = True
            continue
        if options.path_mode is PathMode.NONE and folder:
            continue
        if _excluded(path, sources.base, options.exclude):
            chosen.filtered = True
            continue
        newer, older = options.newer_than_ns, options.older_than_ns
        if not folder and (
            (newer is not None and info.st_mtime_ns < newer)
            or (older is not None and info.st_mtime_ns >= older)
        ):
            chosen.filtered = True
            continue
        name = stored_as(path, sources.base, options.path_mode, options.into)
        if name in names:
            chosen.problems.append(f"not archived, the name is already taken: {name}")
            continue
        names.add(name)
        offered.add(name)
        was = present.get(name)
        if was is not None:
            if was.is_dir != folder and not folder:
                raise ArchiveError(ErrorKind.USAGE, f"a folder has that name: {name}")
            if mode is UpdateMode.SKIP_EXISTING or (folder and was.is_dir):
                continue
            if mode is not UpdateMode.ADD_REPLACE:
                # ZIP keeps whole seconds.
                before = (was.mtime_ns or 0) // _SECOND
                changed = info.st_mtime_ns // _SECOND > before
                if mode is UpdateMode.SYNCHRONIZE:
                    changed = changed or was.size != info.st_size
                if not changed:
                    continue
            chosen.drop.append(name)
        elif mode is UpdateMode.FRESHEN:
            continue
        chosen.items.append((path, name))
        chosen.size += 0 if folder else info.st_size
    if mode is UpdateMode.SYNCHRONIZE:
        parents = {
            "/".join(parts[: n + 1])
            for parts in (name.split("/") for name in offered)
            for n in range(len(parts))
        }
        chosen.drop += [path for path in present if path not in parents]
    return chosen
