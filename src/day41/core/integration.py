"""How Day 41 is known to the desktop. No Qt here."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

DESKTOP_FILE = "io.github.cgillinger.day41.desktop"
TYPES = (
    "application/vnd.rar",
    "application/zip",
    "application/x-7z-compressed",
    "application/x-compressed-tar",
    "application/x-tar",
    "application/gzip",
    "application/x-bzip2",
    "application/x-xz",
)
_TIMEOUT = 2.0


def _program() -> str | None:
    return shutil.which("xdg-mime")


def _run(arguments: list[str]) -> str | None:
    """The output, or None when xdg-mime is absent, fails or takes too long."""
    program = _program()
    if program is None:
        return None
    try:
        done = subprocess.run(  # noqa: S603 - fixed words and our own types
            [program, *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def defaults() -> dict[str, bool] | None:
    """For each type, whether Day 41 opens it. None: it cannot be asked. Blocks."""
    found: dict[str, bool] = {}
    for kind in TYPES:
        answer = _run(["query", "default", kind])
        if answer is None:
            return None
        found[kind] = answer == DESKTOP_FILE
    return found


def make_default(kinds: list[str]) -> list[str]:
    """Those that could not be set. Blocks."""
    return [kind for kind in kinds if _run(["default", DESKTOP_FILE, kind]) is None]


def _data_folders() -> list[Path]:
    own = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [Path(folder) for folder in (own, *shared.split(":")) if folder.startswith("/")]


def _installed(name: str) -> bool:
    return any((folder / name).is_file() for folder in _data_folders())


def dolphin_menu_installed() -> bool:
    stem = DESKTOP_FILE.removesuffix(".desktop")
    return all(_installed(f"kio/servicemenus/{stem}.{verb}.desktop") for verb in ("add", "extract"))


def nautilus_menu_installed() -> bool:
    return _installed("nautilus-python/extensions/day41_menu.py")
