"""Writing split 7z and ZIP sets with 7z (ADR 0011, "Volumes")."""

from __future__ import annotations

import os
from contextlib import suppress
from pathlib import Path

from day41.backends.shared.files import rename_new
from day41.core import split
from day41.core.models import ArchiveError, ErrorKind


def refuse_existing(target: Path) -> None:
    """A part left over from another set would be read as part of the new one."""
    try:
        names = os.listdir(target.parent)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {target.parent}") from error
    for name in names:
        found = split.numbered(name)
        if found and found[0] == target.name:
            raise ArchiveError(ErrorKind.CREATE, f"already exists: {target.with_name(name)}")


def publish(made: Path, target: Path) -> Path:
    """Move ``made.001``, … to ``target.001``, …, all or none. Returns the first."""
    moved: list[Path] = []
    try:
        for part in split.whole_set(made.with_name(f"{made.name}.001")):
            destination = target.with_name(target.name + part.name[len(made.name) :])
            rename_new(part, destination)
            moved.append(destination)
    except OSError as error:
        for path in moved:
            with suppress(OSError):
                path.unlink()
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target}") from error
    return moved[0]
