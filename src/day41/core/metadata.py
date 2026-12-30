"""Linux file properties that RAR drops: tags, access lists and holes (ADR 0007)."""

from __future__ import annotations

import os
import stat
import threading
from dataclasses import dataclass
from pathlib import Path

MEMBER_NAME = ".day41-metadata.json"


@dataclass(frozen=True, slots=True)
class MetadataFinding:
    """Number of items that would lose something in a plain RAR archive."""

    attributes: int = 0
    access_lists: int = 0
    sparse: int = 0

    def __bool__(self) -> bool:
        return bool(self.attributes or self.access_lists or self.sparse)


def has_holes(path: str, info: os.stat_result) -> bool:
    """Fewer blocks than bytes can also mean compression, so the file system is asked."""
    if not stat.S_ISREG(info.st_mode) or info.st_blocks * 512 >= info.st_size:
        return False
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        return os.lseek(fd, 0, os.SEEK_HOLE) < info.st_size
    finally:
        os.close(fd)


def find_metadata(sources: list[Path], cancel: threading.Event) -> MetadataFinding:
    """Blocking. Unreadable items are passed over."""
    attributes = access_lists = sparse = 0
    pending = [os.fspath(source) for source in sources]
    while pending and not cancel.is_set():
        path = pending.pop()
        try:
            info = os.lstat(path)
            if stat.S_ISDIR(info.st_mode):
                with os.scandir(path) as found:
                    pending.extend(item.path for item in found)
            elif not stat.S_ISREG(info.st_mode):
                continue
        except OSError:
            continue
        try:
            names = os.listxattr(path, follow_symlinks=False)
        except OSError:
            names = []
        attributes += any(name.startswith("user.") for name in names)
        access_lists += any(name.startswith("system.posix_acl_") for name in names)
        try:
            sparse += has_holes(path, info)
        except OSError:
            pass
    return MetadataFinding(attributes, access_lists, sparse)
