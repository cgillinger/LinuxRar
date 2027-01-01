"""The names of split 7z and ZIP sets. ``core.volumes`` asks here for these.

Numbered: ``x.7z.001``, ``x.7z.002``, … and ``x.zip.001``, …; the set starts at ``.001``.
Split ZIP, as WinRAR and Info-ZIP name it: ``x.z01``, ``x.z02``, …, ``x.zip``. The
``.zip`` comes last and holds the directory, so a reader starts there.
"""

from __future__ import annotations

import re
import struct
from itertools import count
from pathlib import Path

_NUMBERED = re.compile(r"(?P<base>.+\.(?:7z|zip))\.(?P<number>\d{3,})", re.IGNORECASE)
_EARLIER = re.compile(r"(?P<stem>.+)\.z(?P<number>\d{2,})", re.IGNORECASE)
_LAST = re.compile(r"(?P<stem>.+)\.zip", re.IGNORECASE)
_END = b"PK\x05\x06"
_TAIL = 22 + 0xFFFF  # the end record and the longest comment


def numbered(name: str) -> tuple[str, int] | None:
    """("x.7z", 2) for "x.7z.002"."""
    found = _NUMBERED.fullmatch(name)
    return (found["base"], int(found["number"])) if found else None


def earlier(name: str) -> tuple[str, int] | None:
    """("x", 2) for "x.z02"."""
    found = _EARLIER.fullmatch(name)
    return (found["stem"], int(found["number"])) if found else None


def disks_before(path: Path) -> int:
    """Blocking. How many files a ZIP says come before this one; 0 for a whole ZIP."""
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - _TAIL))
            tail = stream.read()
    except OSError:
        return 0
    at = tail.rfind(_END)
    if at < 0 or at + 6 > len(tail):
        return 0
    return int(struct.unpack_from("<H", tail, at + 4)[0])


def last_part(path: Path) -> Path | None:
    """Blocking. The ``.zip`` of the split set that ``path`` belongs to, if it is there."""
    found = earlier(path.name)
    if found:
        upper = path.suffix[1:2].isupper()
        last = path.with_name(f"{found[0]}.{'ZIP' if upper else 'zip'}")
    elif _LAST.fullmatch(path.name):
        last = path
    else:
        return None
    return last if last.is_file() and disks_before(last) else None


def is_split(path: Path) -> bool:
    """Blocking. Whether ``path`` is named and, for ``.zip``, made as part of a set."""
    return numbered(path.name) is not None or last_part(path) is not None


def members(path: Path) -> list[Path]:
    """Blocking. The files on disk that belong to the set of ``path``."""
    found = numbered(path.name)
    if found:
        others = (p for p in path.parent.iterdir() if (numbered(p.name) or ("",))[0] == found[0])
        return sorted(others, key=lambda p: numbered(p.name) or ("", 0))
    last = last_part(path)
    if last is None:
        return [path]
    stem = last.name[: -len(".zip")]
    parts = [p for p in path.parent.iterdir() if (earlier(p.name) or ("",))[0] == stem]
    return [*sorted(parts, key=lambda p: earlier(p.name) or ("", 0)), last]


def whole_set(path: Path) -> list[Path]:
    """Blocking. Exactly the files a reader of the set uses: numbers without a gap, and
    for a split ZIP as many as its directory counts. A stray file is not one of them."""
    found = numbered(path.name)
    if found:
        have = {(numbered(p.name) or ("", 0))[1]: p for p in members(path)}
        parts = []
        for number in count(1):
            if number not in have:
                break
            parts.append(have[number])
        return parts
    last = last_part(path)
    if last is None:
        return [path]
    wanted = disks_before(last)
    return [p for p in members(last) if p == last or (earlier(p.name) or ("", 0))[1] <= wanted]


def first(path: Path) -> Path:
    """Blocking. Where a reader starts, if that file is there, else ``path``."""
    found = numbered(path.name)
    if found:
        start = path.with_name(f"{found[0]}.001")
        return start if start.is_file() else path
    return last_part(path) or path


def missing(path: Path) -> str:
    """Blocking. The name of a file the set certainly lacks, else "". Of a numbered set
    nobody knows where it ends, so only a gap counts."""
    found = numbered(path.name)
    if found:
        have = {(numbered(p.name) or ("", 0))[1] for p in members(path)}
        for number in range(1, max(have, default=0)):
            if number not in have:
                return f"{found[0]}.{number:03}"
        return ""
    last = last_part(path)
    if last is None:
        return ""
    have = {(earlier(p.name) or ("", 0))[1] for p in members(last) if p != last}
    stem = last.name[: -len(".zip")]
    for number in range(1, disks_before(last) + 1):
        if number not in have:
            return f"{stem}.z{number:02}"
    return ""
