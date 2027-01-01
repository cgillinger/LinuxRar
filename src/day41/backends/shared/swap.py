"""Change an archive by working on a private copy beside it and swapping it in."""

from __future__ import annotations

import errno
import os
import stat
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from day41.backends.shared.files import remove_tree
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import JobControl, Progress, ProgressCallback

_BLOCK = 1 << 20


class PrivateCopy:
    def __init__(self, original: Path, stage: Path, name: str = "copy.rar") -> None:
        self.original = original
        self.stage = stage
        self.path = stage / name
        self._info = original.stat()

    def commit(self, control: JobControl) -> None:
        """Replace the original, unless someone else changed it or the job was cancelled."""
        if control.cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)
        now = self.original.stat()
        if (now.st_size, now.st_mtime_ns) != (self._info.st_size, self._info.st_mtime_ns):
            raise ArchiveError(ErrorKind.WRITE, "the archive changed meanwhile")
        os.chmod(self.path, stat.S_IMODE(self._info.st_mode))
        try:
            names = os.listxattr(self.original)
        except OSError as error:
            if error.errno != errno.EOPNOTSUPP:
                raise
            names = []  # the file system has no tags to keep
        for name in names:
            # The archive's own tags and access list.
            if name.startswith("user.") or name == "system.posix_acl_access":
                os.setxattr(self.path, name, os.getxattr(self.original, name))
        os.replace(self.path, self.original)


@contextmanager
def private_copy(
    archive: Path,
    control: JobControl,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    percent: int = 100,
    copy: bool = True,
    name: str = "copy.rar",
) -> Iterator[PrivateCopy]:
    """``percent`` is the free space needed, relative to the archive's size. Without
    ``copy`` the caller makes the new archive at ``path`` itself."""
    real = Path(os.path.realpath(archive))
    try:
        stage = Path(tempfile.mkdtemp(prefix=".day41-", dir=real.parent))
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {real.parent}") from error
    try:
        work = PrivateCopy(real, stage, name)
        size = real.stat().st_size
        if free(stage) < size * percent // 100:
            raise ArchiveError(ErrorKind.WRITE, "not enough space to work on a copy")
        if not copy:
            yield work
            return
        with real.open("rb") as source, work.path.open("xb") as target:
            copied, shown = 0, -1
            while block := source.read(_BLOCK):
                while control.paused and not control.cancel.is_set():
                    time.sleep(0.05)
                if control.cancel.is_set():
                    raise ArchiveError(ErrorKind.CANCELLED)
                target.write(block)
                copied += len(block)
                done = min(copied * 100 // max(size, 1), 100)
                if done != shown:
                    shown = done
                    progress(Progress(total_percent=done, copying=True))
        progress(Progress(unknown=True))
        yield work
    except OSError as error:
        raise ArchiveError(ErrorKind.WRITE, f"{error.strerror}: {error.filename}") from error
    finally:
        remove_tree(stage)


@contextmanager
def new_folder(target: Path) -> Iterator[Path]:
    """A private folder beside a new archive, so that it can be renamed into place."""
    try:
        stage = Path(tempfile.mkdtemp(prefix=".day41-", dir=target.parent))
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target.parent}") from error
    try:
        yield stage
    finally:
        remove_tree(stage)
