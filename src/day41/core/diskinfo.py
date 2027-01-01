"""Counts what is in files and folders on disk and estimates how well it compresses.

No symlink is followed and only regular files are ever opened. Names are returned as
they are on disk; whoever shows them has to escape them.
"""

from __future__ import annotations

import heapq
import os
import stat
import threading
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

LIMIT = 1_000_000  # entries
SAMPLE_BYTES = 64 * 1024 * 1024
CHUNK = 1024 * 1024  # of one file in each round over the files
CANDIDATES = 4096  # the biggest files are remembered for the sample
_BLOCK = 64 * 1024


@dataclass
class Totals:
    """Filled in while the walk runs, so that the numbers can be shown as they grow."""

    files: int = 0
    folders: int = 0
    links: int = 0  # symbolic links
    size: int = 0  # of the regular files
    on_disk: int = 0  # of everything, folders and links too
    unreadable: int = 0
    entries: int = 0
    largest: tuple[int, str] | None = None  # size, path
    newest_ns: int | None = None  # of the regular files
    by_type: dict[str, tuple[int, int]] = field(default_factory=dict)  # suffix: files, size
    biggest: list[tuple[int, str]] = field(default_factory=list)  # a heap, for the sample
    limited: bool = False
    cancelled: bool = False

    def top_types(self, count: int = 10) -> list[tuple[str, int, int]]:
        """(suffix, files, size), the biggest first. Call it when the walk is over."""
        rows = [(suffix, files, size) for suffix, (files, size) in self.by_type.items()]
        return sorted(rows, key=lambda row: (-row[2], -row[1], row[0]))[:count]

    def _add(self, path: str, info: os.stat_result) -> None:
        self.entries += 1
        self.on_disk += info.st_blocks * 512
        if stat.S_ISLNK(info.st_mode):
            self.links += 1
        elif stat.S_ISDIR(info.st_mode):
            self.folders += 1
        elif stat.S_ISREG(info.st_mode):
            size = info.st_size
            self.files += 1
            self.size += size
            if self.largest is None or size > self.largest[0]:
                self.largest = (size, path)
            if self.newest_ns is None or info.st_mtime_ns > self.newest_ns:
                self.newest_ns = info.st_mtime_ns
            suffix = os.path.splitext(os.path.basename(path))[1].lower()
            files, total = self.by_type.get(suffix, (0, 0))
            self.by_type[suffix] = (files + 1, total + size)
            if size:
                if len(self.biggest) < CANDIDATES:
                    heapq.heappush(self.biggest, (size, path))
                else:
                    heapq.heappushpop(self.biggest, (size, path))


def walk(
    paths: Sequence[str],
    totals: Totals,
    cancel: threading.Event,
    *,
    contents: bool = False,
    limit: int = LIMIT,
) -> Totals:
    """Count ``paths`` and all below them into ``totals``.

    With ``contents`` the paths are folders whose contents are counted, not themselves.
    """
    folders: list[str] = []

    def take(path: str, info: os.stat_result) -> bool:
        if totals.entries >= limit:
            totals.limited = True
            return False
        totals._add(path, info)
        if stat.S_ISDIR(info.st_mode):
            folders.append(path)
        return True

    for path in paths:
        if cancel.is_set():
            break
        if contents:
            folders.append(path)
            continue
        try:
            info = os.lstat(path)
        except OSError:
            totals.unreadable += 1
            continue
        if not take(path, info):
            return totals

    while folders and not cancel.is_set():
        folder = folders.pop()
        try:
            with os.scandir(folder) as found:
                for item in found:
                    if cancel.is_set():
                        break
                    try:
                        info = item.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    except OSError:
                        totals.unreadable += 1
                        continue
                    if not take(item.path, info):
                        return totals
        except OSError:
            totals.unreadable += 1
    totals.cancelled = cancel.is_set()
    return totals


@dataclass
class Estimate:
    sampled: int = 0  # bytes read
    packed: int = 0  # bytes they became
    cancelled: bool = False

    @property
    def ratio(self) -> float | None:
        """Packed size by size, as the archive's ratio; ``None`` without a sample."""
        return self.packed / self.sampled if self.sampled else None


def _open_file(path: str) -> int | None:
    """A descriptor only for a regular file: a pipe or a device could block for ever."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    if stat.S_ISREG(os.fstat(handle).st_mode):
        return handle
    os.close(handle)
    return None


def estimate(
    files: Sequence[tuple[int, str]],
    cancel: threading.Event,
    progress: Callable[[int], None] = lambda _: None,
    *,
    sample: int = SAMPLE_BYTES,
    chunk: int = CHUNK,
) -> Estimate:
    """Compress a sample of ``files`` (size, path) with zlib level 6.

    The first ``chunk`` bytes of each file are read, the biggest file first, then the
    next ``chunk`` of each, until ``sample`` bytes have been read.
    """
    result = Estimate()
    compressor = zlib.compressobj(6)
    waiting = sorted(files, reverse=True)
    offset = 0
    while waiting and result.sampled < sample and not cancel.is_set():
        longer = []
        for size, path in waiting:
            if result.sampled >= sample or cancel.is_set():
                break
            handle = _open_file(path)
            if handle is None:
                continue
            try:
                want = min(chunk, sample - result.sampled)
                done = 0
                while done < want and not cancel.is_set():
                    block = os.pread(handle, min(_BLOCK, want - done), offset + done)
                    if not block:
                        break
                    done += len(block)
                    result.sampled += len(block)
                    result.packed += len(compressor.compress(block))
                    progress(result.sampled)
                if done == chunk and size > offset + chunk:
                    longer.append((size, path))
            except OSError:
                pass
            finally:
                os.close(handle)
        waiting = longer
        offset += chunk
    result.packed += len(compressor.flush())
    result.cancelled = cancel.is_set()
    return result
