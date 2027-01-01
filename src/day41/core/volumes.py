"""The names of RAR volumes, and what the files beside one of them say. Split 7z and
ZIP sets are handed to ``core.split``.

New style: ``x.part1.rar`` … ``x.partN.rar``. Old style: ``x.rar``, ``x.r00``,
``x.r01`` … ``x.r99``. Everything is computed from names and from the volume's own
header, never from the engine's messages.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from day41.core import split

_NEW = re.compile(r"(?P<stem>.+)\.part(?P<number>\d+)\.rar", re.IGNORECASE)
_OLD = re.compile(r"(?P<stem>.+)\.(?P<kind>rar|r(?P<number>\d\d))", re.IGNORECASE)
_RAR4 = b"Rar!\x1a\x07\x00"
_RAR5 = b"Rar!\x1a\x07\x01\x00"


@dataclass(frozen=True, slots=True)
class Volume:
    stem: str
    number: int  # from 1; "x.rar" is the first of the old style
    old: bool


def parse(name: str) -> Volume | None:
    """What a volume of this name would be. A single ``x.rar`` parses as well."""
    new = _NEW.fullmatch(name)
    if new:
        return Volume(new["stem"], int(new["number"]), False)
    old = _OLD.fullmatch(name)
    if old:
        number = 1 if old["number"] is None else int(old["number"]) + 2
        return Volume(old["stem"], number, True)
    return None


def _name(like: str, number: int) -> str:
    """The name of volume ``number`` in the set that the file ``like`` is named for."""
    new = _NEW.fullmatch(like)
    if new:
        width = len(new["number"])
        return f"{like[: new.start('number')]}{number:0{width}}{like[new.end('number') :]}"
    old = _OLD.fullmatch(like)
    if old is None:
        raise ValueError(like)
    upper = old["kind"].isupper()
    if number == 1:
        extension = "RAR" if upper else "rar"
    else:
        extension = f"{'R' if upper else 'r'}{number - 2:02}"
    return f"{old['stem']}.{extension}"


def members(path: Path) -> list[Path]:
    """Blocking. The files beside ``path`` that are named as volumes of its set."""
    given = parse(path.name)
    if given is None:
        return split.members(path)
    if given.old and given.number == 1 and is_volume(path) is False:
        return [path]  # "x.r00" beside a plain "x.rar" belongs to something else
    found = []
    for other in path.parent.iterdir():
        volume = parse(other.name)
        if volume and volume.stem == given.stem and volume.old == given.old:
            found.append(other)
    return sorted(found)


def first(path: Path) -> Path:
    """Blocking. The first volume if ``path`` is a later one and it is there, else ``path``."""
    given = parse(path.name)
    if given is None:
        return split.first(path)
    if given.number == 1:
        return path
    start = path.with_name(_name(path.name, 1))
    if not start.is_file() or is_volume(path) is False or is_volume(start) is False:
        return path
    return start


def first_absent(path: Path) -> Path | None:
    """Blocking. The first volume of the set that is not on disk."""
    if parse(path.name) is None:
        return None
    for number in count(1):
        candidate = path.with_name(_name(path.name, number))
        if not candidate.is_file():
            return candidate
    raise AssertionError  # count() does not end


def missing_for(path: Path, reported: bool) -> str:
    """Blocking. The name of the volume that is lacking when work on ``path`` failed,
    else "". ``reported``: the engine said that a volume is missing (exit code 6).
    Without that, only a gap before ``path`` counts: nobody knows where a set ends."""
    given = parse(path.name)
    if given is None:
        return split.missing(path)
    if is_volume(path) is False:
        return ""
    absent = first_absent(path)
    volume = None if absent is None else parse(absent.name)
    if absent is None or volume is None or not (reported or volume.number < given.number):
        return ""
    return absent.name


def is_rar4(path: Path) -> bool:
    """Blocking. The old RAR format, which stores names in the code page of DOS."""
    try:
        with path.open("rb") as stream:
            return stream.read(len(_RAR4)) == _RAR4
    except OSError:
        return False


def is_volume(path: Path) -> bool | None:
    """Blocking. From the main header; ``None`` if it cannot be told (not a RAR file,
    or encrypted headers)."""
    try:
        with path.open("rb") as stream:
            head = stream.read(64)
    except OSError:
        return None
    if head.startswith(_RAR4):
        # CRC (2), type (1), flags (2), size (2); MHD_VOLUME is the lowest flag.
        if len(head) < 14 or head[9] != 0x73:
            return None
        return bool(head[10] & 0x01)
    if not head.startswith(_RAR5):
        return None
    at = len(_RAR5) + 4  # CRC32

    def number() -> int:
        nonlocal at
        value = 0
        for shift in range(0, 64, 7):
            byte = head[at]
            at += 1
            value |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
        return value

    try:
        number()  # header size
        if number() != 1:  # not the main header: an encryption header hides it
            return None
        if number() & 0x0001:  # an extra area: its size comes before the archive flags
            number()
        return bool(number() & 0x0001)
    except IndexError:
        return None
