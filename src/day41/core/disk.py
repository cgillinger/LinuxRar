"""Reads one disk folder. Blocking: call from a worker thread. No Qt imports here."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DiskEntry:
    """A file or folder on disk. ``path`` may hold surrogate-escaped bytes."""

    name: str
    path: str
    is_dir: bool
    size: int = 0
    mtime_ns: int | None = None

    @property
    def hidden(self) -> bool:
        return self.name.startswith(".")


def list_folder(folder: str) -> list[DiskEntry]:
    """Raise ``OSError`` if the folder cannot be read; skip entries that vanish."""
    entries = []
    with os.scandir(folder) as found:
        for item in found:
            try:
                try:
                    info = item.stat()
                except OSError:  # broken or forbidden link target: show the link
                    info = item.stat(follow_symlinks=False)
            except OSError:
                continue
            is_dir = stat.S_ISDIR(info.st_mode)
            entries.append(
                DiskEntry(
                    item.name, item.path, is_dir, 0 if is_dir else info.st_size, info.st_mtime_ns
                )
            )
    return entries
