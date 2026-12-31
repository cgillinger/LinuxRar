"""What is to be archived, looked at before any engine runs."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass

from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import CreateOptions, PathMode, UpdateMode


def walk(source: str) -> Iterator[str]:
    yield source
    if stat.S_ISDIR(os.lstat(source).st_mode):
        with os.scandir(source) as found:
            for item in found:
                yield from walk(item.path)


def _check_name(path: str) -> bool:
    """False for a pipe, socket or device. The engine leaves out names that are
    not UTF-8 and still reports success."""
    try:
        path.encode()
    except UnicodeEncodeError:
        raise ArchiveError(
            ErrorKind.ENCODING, f"the name is not valid UTF-8: {shown(path)}"
        ) from None
    mode = os.lstat(path).st_mode
    return stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)


def shown(path: str) -> str:
    return path.encode("utf-8", "backslashreplace").decode()


@dataclass(slots=True)
class Sources:
    base: str
    names: list[str]  # relative to base
    items: list[str]  # every file, folder and link below them
    special: list[str]


def find_sources(options: CreateOptions) -> Sources:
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
            for item in walk(path):
                (items if _check_name(item) else special).append(item)
            if not os.path.islink(path) and os.path.realpath(path) == archive:
                raise ArchiveError(ErrorKind.USAGE, "the archive cannot be added to itself")
            if path not in special:
                kept.append(path)
        if not kept:
            raise ArchiveError(ErrorKind.NO_FILES, "nothing that can be archived")
        base = os.path.commonpath([os.path.dirname(path) for path in kept])
        names = [os.path.relpath(path, base) for path in kept]
        if options.update_mode is UpdateMode.SYNCHRONIZE:
            # What the engine cannot read it would remove from the archive.
            for item in items:
                if os.path.isfile(item) and not os.path.islink(item):
                    with open(item, "rb"):
                        pass
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename!r}") from error
    return Sources(base, names, items, special)


def stored_as(path: str, base: str, mode: PathMode, into: str = "") -> str:
    if into:
        return f"{into.strip('/')}/{stored_as(path, base, mode)}"
    if mode is PathMode.FULL:
        return path.lstrip(os.sep)
    if mode is PathMode.NONE:
        return os.path.basename(path)
    return os.path.relpath(path, base)
