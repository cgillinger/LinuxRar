"""The archive formats by name, and what can be chosen when one is created. No Qt here."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Flag, auto


class Choice(Flag):
    """Settings of the archiving dialog that not every format has."""

    NONE = 0
    LEVEL = auto()
    PASSWORD = auto()
    ENCRYPT_NAMES = auto()
    SOLID = auto()
    THREADS = auto()
    COMMENT = auto()
    NO_PATHS = auto()  # PathMode.NONE
    UPDATE = auto()  # adding to an existing archive, and the update modes
    VOLUMES = auto()  # ZIP volumes need 7z
    # Dictionary, recovery, recovery volumes, lock, versions, quick open, BLAKE2, references,
    # hard links as links, owner, other times, "store without compression" and Linux
    # properties. Only RAR has these here.
    RAR = auto()


_ALL = ~Choice.NONE


@dataclass(frozen=True, slots=True)
class Format:
    name: str  # also what the dialog shows
    suffix: str
    choices: Choice


RAR = Format("RAR", ".rar", _ALL)
ZIP = Format(
    "ZIP",
    ".zip",
    Choice.LEVEL
    | Choice.PASSWORD
    | Choice.COMMENT
    | Choice.NO_PATHS
    | Choice.UPDATE
    | Choice.VOLUMES,
)
SEVEN_ZIP = Format(
    "7z",
    ".7z",
    Choice.LEVEL
    | Choice.PASSWORD
    | Choice.ENCRYPT_NAMES
    | Choice.SOLID
    | Choice.THREADS
    | Choice.UPDATE
    | Choice.VOLUMES,
)
_TAR = Choice.NO_PATHS | Choice.UPDATE
TAR_GZ = Format("TAR.GZ", ".tar.gz", _TAR | Choice.LEVEL)
TAR_BZ2 = Format("TAR.BZ2", ".tar.bz2", _TAR | Choice.LEVEL)
TAR_XZ = Format("TAR.XZ", ".tar.xz", _TAR | Choice.LEVEL)
TAR_ZST = Format("TAR.ZST", ".tar.zst", _TAR | Choice.LEVEL)
TAR = Format("TAR", ".tar", _TAR)

# What can be created, in the order the dialog shows it.
CREATABLE = (RAR, ZIP, SEVEN_ZIP, TAR_GZ, TAR_XZ, TAR_ZST, TAR_BZ2, TAR)

_SHORT = {
    ".tgz": TAR_GZ,
    ".tbz2": TAR_BZ2,
    ".tbz": TAR_BZ2,
    ".txz": TAR_XZ,
    ".tzst": TAR_ZST,
}

_TAR_PACKED = r"tar\.(?:gz|bz2|xz|zst|lz4|lzma|lz|z)|tgz|tbz2?|txz|tzst|tlz|taz"
_PLAIN = (
    "rar|zip|7z|tar|cab|arj|lzh|lha|iso|cpio|deb|rpm|xar|jar|cbz|cbr|gz|bz2|xz|zst|lz4|lzma|lz|z"
)
_SUFFIX = re.compile(
    rf"(?:\.part\d+\.rar|\.(?:zip|7z)\.\d{{3}}|\.(?:{_TAR_PACKED}|{_PLAIN}))$", re.I
)

# Files in an archive format that belong to another program. Opening one from the list
# starts that program; "Open archive" still shows what is inside.
_DOCUMENT = re.compile(
    r"\.(?:docx|docm|dotx|xlsx|xlsm|xltx|pptx|pptm|potx|od[tspgfbm]|ot[tspg]|epub|jar|apk|"
    r"xpi|kra|ora|sla|3mf|vsdx|whl|svgz|flatpak|rpm|deb|iso)$",
    re.I,
)


def by_name(name: str) -> Format | None:
    """The creatable format a file name asks for."""
    lower = name.lower()
    for short, found in _SHORT.items():
        if lower.endswith(short):
            return found
    return next((f for f in CREATABLE if lower.endswith(f.suffix)), None)


def stem(name: str) -> str:
    """The name without the suffix of any archive format. Unchanged without one."""
    return _SUFFIX.sub("", name)


def is_document(name: str) -> bool:
    return _DOCUMENT.search(name) is not None
