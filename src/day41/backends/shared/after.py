"""Removing the sources after archiving, or the volumes after extracting.

We do this ourselves instead of "-df" and "-dw": only what is provably in the new,
tested archive and has not changed since before it was read may go.
"""

from __future__ import annotations

import os
import stat
from collections import Counter
from collections.abc import Sequence

from day41.core.models import ArchiveEntry

Snapshot = dict[str, tuple[int, int, int, int, int]]


def identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def snapshot(items: Sequence[str]) -> Snapshot:
    return {item: identity(os.lstat(item)) for item in items}


def _wipe(path: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW)
    try:
        left = os.fstat(fd).st_size
        while left > 0:
            left -= os.write(fd, bytes(min(left, 1 << 20)))
        os.fsync(fd)
        os.ftruncate(fd, 0)
    finally:
        os.close(fd)


def _same_time(stored: int | None, now: int, precision_ns: int) -> bool:
    return stored is not None and stored // precision_ns == now // precision_ns


def remove_sources(
    before: Snapshot,
    stored: dict[str, str],
    entries: list[ArchiveEntry],
    wipe: bool,
    time_stored: bool,
    precision_ns: int = 1,
) -> list[str]:
    """Returns what was left and why. ``stored`` maps each source item to its name.

    ``time_stored`` false is only allowed for a new archive: then nothing in it can
    be an older file of the same name and size.
    """
    archived = {entry.path: entry for entry in entries}
    shared = Counter(stored.values())
    kept: list[str] = []
    folders: list[str] = []
    for item, was in before.items():
        name = stored[item]
        entry = archived.get(name)
        try:
            info = os.lstat(item)
            if stat.S_ISDIR(info.st_mode):
                folders.append(item)
                continue
            proven = entry is not None and shared[name] == 1
            if proven and entry is not None and stat.S_ISREG(info.st_mode):
                proven = entry.size == info.st_size and (
                    not time_stored or _same_time(entry.mtime_ns, info.st_mtime_ns, precision_ns)
                )
            if not proven or identity(info) != was:
                kept.append(f"kept, not certainly in the archive as it is: {item!r}")
                continue
            if wipe and stat.S_ISREG(info.st_mode):
                if info.st_nlink > 1:
                    kept.append(f"kept, has other hard links: {item!r}")
                    continue
                _wipe(item)
            os.unlink(item)
        except OSError as error:
            kept.append(f"kept, {error.strerror}: {item!r}")
    # Deepest first. A folder that still holds something stays.
    for folder in sorted(folders, key=len, reverse=True):
        if stored[folder] in archived:
            try:
                os.rmdir(folder)
            except OSError:
                pass
    return kept
