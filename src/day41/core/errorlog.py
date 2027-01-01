"""One line for every job that failed, when the user asked for it. No Qt here.

Messages never hold a password. The scrub is a second fence, not the first.
"""

from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

LIMIT = 1 << 20
_FIELD = 2000  # characters of one field
_REMOVED = "[removed]"
_SWITCH = re.compile(r"(?<![^\s'\"=])-(hp|p)[^ ]+")
_PASSWORD = re.compile(r"(password\s*=).*", re.IGNORECASE)
_KEY = re.compile(r"[A-Za-z0-9+/=]{40}")


def log_file() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(state, "day41", "errors.log")


def _key_material(line: str) -> bool:
    if "rarreg" in line.lower():
        return True
    # A path has slashes as base64 does: judge each of its parts by itself.
    return any(
        _KEY.search(part)
        for word in line.split()
        for part in (word.split("/") if word.startswith(("/", "'/", '"/')) else [word])
    )


def scrub(text: str) -> str:
    """Safe to write, and on one line."""
    lines = []
    for line in text[: _FIELD * 4].splitlines():
        if _key_material(line):
            line = _REMOVED
        else:
            line = _SWITCH.sub(rf"-\1{_REMOVED}", line)
            line = _PASSWORD.sub(rf"\1{_REMOVED}", line)
        # Names are hostile: nothing may start a line or steer a terminal.
        lines.append("".join(c if c.isprintable() else " " for c in line))
    return " ".join(lines)[:_FIELD]


def record(kind: str, operation: str, archive: str, message: str, path: Path | None = None) -> None:
    """Never fails: a log that cannot be written must not disturb the job."""
    path = path or log_file()
    fields = [datetime.now().astimezone().isoformat(timespec="seconds"), kind, operation]
    fields += [scrub(archive), scrub(message)]
    line = (" | ".join(fields) + "\n").encode("utf-8", "backslashreplace")
    try:
        _make_folder(path.parent)
        _make_room(path, len(line))
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "ab") as stream:
            stream.write(line)
    except OSError:
        pass


def _make_folder(folder: Path) -> None:
    if not folder.is_dir():
        _make_folder(folder.parent)
        folder.mkdir(mode=0o700, exist_ok=True)


def _make_room(path: Path, needed: int) -> None:
    """Drop the oldest half when the next line would not fit."""
    try:
        if path.stat().st_size + needed <= LIMIT:
            return
    except FileNotFoundError:
        return
    with path.open("rb") as stream:
        stream.seek(-min(LIMIT // 2, path.stat().st_size), os.SEEK_END)
        stream.readline()  # the rest of a cut line
        kept = stream.read()
    fd, name = tempfile.mkstemp(prefix=".errors-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(kept)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
