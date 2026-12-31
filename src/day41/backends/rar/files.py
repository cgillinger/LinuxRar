"""File system steps that never overwrite, follow links or leave things behind."""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import stat
from pathlib import Path

_RENAME_NOREPLACE = 1
_AT_FDCWD = -100
_NO_LINKS = (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS)


def rename_new(
    source: str | Path,
    target: str | Path,
    src_dir_fd: int | None = None,
    dst_dir_fd: int | None = None,
) -> None:
    """Rename, raising ``FileExistsError`` instead of ever replacing ``target``."""
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is not None:
        status = renameat2(
            _AT_FDCWD if src_dir_fd is None else src_dir_fd,
            os.fsencode(source),
            _AT_FDCWD if dst_dir_fd is None else dst_dir_fd,
            os.fsencode(target),
            _RENAME_NOREPLACE,
        )
        if status == 0:
            return
        code = ctypes.get_errno()
        if code not in (errno.EINVAL, errno.ENOSYS):
            raise OSError(code, os.strerror(code), str(target))
    # File systems without the flag: a hard link fails if the target exists.
    try:
        os.link(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd, follow_symlinks=False)
    except OSError as error:
        if error.errno not in _NO_LINKS:
            raise
        _reserve_and_replace(source, target, src_dir_fd, dst_dir_fd)
        return
    os.unlink(source, dir_fd=src_dir_fd)


def _reserve_and_replace(
    source: str | Path, target: str | Path, src_dir_fd: int | None, dst_dir_fd: int | None
) -> None:
    """For rclone and the like. Creating the empty file fails if the target exists, so
    only what another program writes to it in the instant before the swap can be lost."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC
    os.close(os.open(target, flags, 0o600, dir_fd=dst_dir_fd))
    try:
        os.replace(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
    except OSError:
        os.unlink(target, dir_fd=dst_dir_fd)
        raise


def remove_tree(path: str | Path) -> None:
    """Remove a staging folder, including folders restored as read-only."""
    pending = [os.fspath(path)]
    while pending:
        folder = pending.pop()
        try:
            os.chmod(folder, stat.S_IRWXU)
            with os.scandir(folder) as found:
                pending.extend(item.path for item in found if item.is_dir(follow_symlinks=False))
        except OSError:
            continue
    shutil.rmtree(path, ignore_errors=True)
