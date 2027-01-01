"""Small JSON files in the configuration folder. No Qt here.

The files are untrusted input: they are read up to a size, and one that is not fully
understood is kept aside before anything is written over it.
"""

from __future__ import annotations

import json
import os
import tempfile
from itertools import count
from pathlib import Path

LIMIT = 256 * 1024


def config_file(name: str) -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(config, "day41", name)


def read(path: Path, limit: int = LIMIT) -> object:
    """Raise ``OSError``, ``ValueError`` or ``RecursionError``."""
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too large")
    return json.loads(data)


def write(path: Path, content: object, faulty: bool) -> None:
    """Atomic. Raises ``OSError``, and then the file is as it was."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if faulty:
        _set_aside(path)
    fd, name = tempfile.mkstemp(prefix=f".{path.stem}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(content, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _set_aside(path: Path) -> None:
    """Keep the file we did not fully understand. A new name, never replacing."""
    for number in count(1):
        try:
            os.link(path, path.with_name(f"{path.name}.bad-{number}"))
            return
        except FileExistsError:
            continue
