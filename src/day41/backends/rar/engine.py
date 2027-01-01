"""Find RARLAB's engine on the user's system. It is never bundled (ADR 0008)."""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from day41.core.models import ArchiveError, ErrorKind
from day41.process.runner import run

MINIMUM_SAFE_VERSION = (7, 30)
_FALLBACK_DIRS = ("~/.local/bin", "/usr/local/bin", "/usr/bin")
# Where RAR for Linux itself looks for its module, after the home folder.
_SFX_SYSTEM = (Path("/usr/local/lib/default.sfx"), Path("/usr/lib/default.sfx"))


@dataclass(frozen=True, slots=True)
class RarEngine:
    path: Path
    version: tuple[int, int]
    can_write: bool

    @property
    def outdated(self) -> bool:
        """Older than the release with the latest known security fixes."""
        return self.version < MINIMUM_SAFE_VERSION


def private_folder() -> Path:
    """Where Day 41 puts the engine when the user lets it fetch one."""
    root = os.environ.get("XDG_DATA_HOME", "")
    base = Path(root) if os.path.isabs(root) else Path.home() / ".local" / "share"
    return base / "day41" / "rar"


def _fallback_folders() -> list[Path]:
    return [*(Path(folder).expanduser() for folder in _FALLBACK_DIRS), private_folder()]


def sfx_module() -> Path | None:
    """The Linux SFX module: our own folder's, the user's, then the system's.

    Anything but a Linux program is passed over: Windows modules are not used."""
    for path in (private_folder() / "default.sfx", Path.home() / "default.sfx", *_SFX_SYSTEM):
        try:
            if path.is_file():
                with path.open("rb") as stream:
                    if stream.read(4) == b"\x7fELF":
                        return path.absolute()
        except OSError:
            continue
    return None


def _is_program(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _find(explicit: Path | None) -> Path:
    chosen = explicit or os.environ.get("DAY41_RAR")
    if chosen:
        # An explicit choice that does not work is an error, not a reason to use another.
        path = Path(chosen).expanduser().absolute()
        if _is_program(path):
            return path
        raise ArchiveError(ErrorKind.ENGINE_MISSING, f"not an executable file: {path}")
    for name in ("rar", "unrar"):
        found = shutil.which(name)
        if found:
            return Path(found).absolute()
        for folder in _fallback_folders():
            path = folder / name
            if _is_program(path):
                return path
    raise ArchiveError(ErrorKind.ENGINE_MISSING, "neither rar nor unrar was found")


def locate(explicit: Path | None = None) -> RarEngine:
    path = _find(explicit)
    try:
        result = run([str(path), "-iver"])
    except OSError as error:
        raise ArchiveError(ErrorKind.ENGINE_MISSING, f"cannot run {path}: {error}") from error
    match = re.fullmatch(rb"\s*(\d+)\.(\d+)[^\n]*\s*", result.stdout)
    if result.exit_code != 0 or match is None:
        raise ArchiveError(ErrorKind.ENGINE_MISSING, f"{path} did not report a version")
    version = (int(match[1]), int(match[2]))
    return RarEngine(path, version, can_write=not path.resolve().name.startswith("unrar"))


def locate_unrar(rar: RarEngine) -> RarEngine:
    """The unrar beside ``rar``, else the one in the search path."""
    beside = rar.path.with_name("unrar")
    found = str(beside) if _is_program(beside) else shutil.which("unrar")
    if found is None:
        fallbacks = (folder / "unrar" for folder in _fallback_folders())
        found = next((str(path) for path in fallbacks if _is_program(path)), None)
    if found is None:
        raise ArchiveError(ErrorKind.ENGINE_MISSING, "unrar was not found")
    engine = locate(Path(found))
    if engine.can_write:
        raise ArchiveError(ErrorKind.ENGINE_MISSING, f"not unrar: {found}")
    return engine
