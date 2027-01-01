"""Private folders for files opened out of archives. No Qt here.

Each running instance owns one session folder and holds a lock on it. A folder
whose lock can be taken is left over from a crash and is removed.
"""

from __future__ import annotations

import fcntl
import os
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path
from typing import IO

_PREFIX = "session-"
_LOCK = ".lock"


def default_root() -> Path:
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return Path(cache, "day41", "open")


class TempStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_root()
        self._session: Path | None = None
        self._lock: IO[str] | None = None
        self._guard = threading.Lock()

    def new_folder(self) -> Path:
        """A fresh, empty folder that only this user can read."""
        with self._guard:
            if self._session is None:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
                session = Path(tempfile.mkdtemp(prefix=_PREFIX, dir=self.root))
                # A sweep, here or in another instance, must never find a lock it
                # can take: hold it before it gets its name.
                unnamed = session / f"{_LOCK}.new"
                self._lock = open(unnamed, "w")
                fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                unnamed.rename(session / _LOCK)
                self._session = session
        return Path(tempfile.mkdtemp(dir=self._session))

    def close(self) -> None:
        with self._guard:
            if self._session is not None:
                shutil.rmtree(self._session, ignore_errors=True)
                self._session = None
            if self._lock is not None:
                self._lock.close()
                self._lock = None

    def sweep(self) -> None:
        """Remove our own leftovers that no running instance holds."""
        try:
            found = list(self.root.iterdir())
        except OSError:
            return
        for folder in found:
            try:
                info = folder.lstat()
                if not (
                    folder.name.startswith(_PREFIX)
                    and stat.S_ISDIR(info.st_mode)
                    and info.st_uid == os.getuid()
                    and folder != self._session
                ):
                    continue
                if not (folder / _LOCK).exists():
                    # Perhaps being set up right now; only an old empty one goes.
                    if time.time() - info.st_mtime > 3600:
                        folder.rmdir()
                    continue
                with open(folder / _LOCK) as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    shutil.rmtree(folder, ignore_errors=True)
            except OSError:  # held by another instance, or gone
                continue
