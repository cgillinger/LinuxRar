"""The evaluation period and the license key (ADR 0004 and 0005).

The engine alone decides whether a key is valid. We read its banner and never
look into a key. Key content never appears in logs or errors.
"""

from __future__ import annotations

import contextlib
import datetime
import os
import re
import stat
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from day41.backends.rar.engine import RarEngine, locate
from day41.core.models import ArchiveError, ErrorKind
from day41.license.api import EVALUATION_DAYS, LicenseState
from day41.process.runner import run

# A real key file is well under a kilobyte.
KEY_LIMIT = 64 * 1024
_OWNER = re.compile(r"^Registered to (.+?)\s*$", re.MULTILINE)


def key_path() -> Path:
    return Path.home() / ".config" / "rar" / "rarreg.key"


def _state_file() -> Path:
    root = os.environ.get("XDG_STATE_HOME", "")
    base = Path(root) if os.path.isabs(root) else Path.home() / ".local" / "state"
    return base / "day41" / "evaluation-start"


class RarLicense:
    def __init__(
        self,
        engine: Callable[[], RarEngine] = locate,
        today: Callable[[], datetime.date] = datetime.date.today,
    ) -> None:
        self._engine = engine
        self._today = today

    def state(self) -> LicenseState:
        engine = self._engine()
        if not engine.can_write:
            # unrar is free of charge: there is nothing to count.
            return LicenseState(registered=False)
        owner = self._owner(engine)
        if owner is not None:
            return LicenseState(registered=True, owner=owner)
        return LicenseState(registered=False, day=self._day())

    def period_open(self) -> bool:
        """True while rar may be used whatever the key. Cheap, and writes nothing."""
        start = self._start()
        return start is None or (self._today() - start).days < EVALUATION_DAYS

    @staticmethod
    def _start() -> datetime.date | None:
        try:
            with _state_file().open("rb") as stream:
                return datetime.date.fromisoformat(stream.read(10).decode("ascii"))
        except (OSError, ValueError):
            return None

    @staticmethod
    def _owner(engine: RarEngine, env: Mapping[str, str] | None = None) -> str | None:
        try:
            result = run([str(engine.path), "-cfg-"], env=env)
        except OSError as error:
            raise ArchiveError(ErrorKind.ENGINE_MISSING, str(error.strerror)) from error
        # Only the banner, above the usage text.
        banner = result.stdout.decode("utf-8", "replace").split("Usage:")[0]
        found = _OWNER.search(banner)
        return found[1] if found else None

    def _day(self) -> int:
        """1 on the first day. A missing or unreadable date starts a new period."""
        today, start = self._today(), self._start()
        if start is None:
            path = _state_file()
            with contextlib.suppress(OSError):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(today.isoformat())
            return 1
        return max(1, (today - start).days + 1)

    def import_key(self, source: Path) -> LicenseState:
        engine = self._engine()
        if not engine.can_write:
            raise ArchiveError(ErrorKind.ENGINE_MISSING, "a key needs rar")
        data = self._read_key(source)
        try:
            # Ask about the new key alone first, so that a working one is not touched.
            with tempfile.TemporaryDirectory(prefix="day41-key-") as home:
                trial = Path(home) / ".config" / "rar" / "rarreg.key"
                self._write(trial, data)
                env = {"HOME": home, "XDG_CONFIG_HOME": str(trial.parent.parent)}
                if self._owner(engine, env) is None:
                    raise ArchiveError(ErrorKind.USAGE, "the engine does not accept this key")
            return self._install(data)
        except OSError as error:
            raise ArchiveError(
                ErrorKind.WRITE, f"cannot store the key: {error.strerror}"
            ) from error

    def _install(self, data: bytes) -> LicenseState:
        target = key_path()
        backup = target.with_name(target.name + ".day41-old")
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        existed = os.path.lexists(target)
        if existed:
            os.replace(target, backup)
        accepted = False
        try:
            self._write(target, data)
            state = self.state()
            if not state.registered:
                raise ArchiveError(ErrorKind.USAGE, "the engine does not accept this key")
            accepted = True
            return state
        finally:
            if not accepted:
                if existed:
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
            else:
                backup.unlink(missing_ok=True)

    @staticmethod
    def _read_key(source: Path) -> bytes:
        try:
            # Non-blocking, so that a pipe cannot hang us before it is refused.
            fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ArchiveError(ErrorKind.OPEN, "the key is not a regular file")
                data = stream.read(KEY_LIMIT + 1)
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {source}") from error
        if not data or len(data) > KEY_LIMIT:
            raise ArchiveError(ErrorKind.USAGE, "this is not a key file: wrong size")
        return data

    @staticmethod
    def _write(target: Path, data: bytes) -> None:
        """Atomically, readable by the owner only."""
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".key-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            os.replace(name, target)
        finally:
            Path(name).unlink(missing_ok=True)
