"""Format-independent data types shared by backends and UI. No Qt imports here."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    """One stored item. ``path`` is untrusted and may contain any character."""

    path: str
    is_dir: bool = False
    size: int = 0
    packed_size: int | None = None
    mtime_ns: int | None = None
    crc: str | None = None
    attributes: str = ""
    encrypted: bool = False
    link_target: str | None = None


@dataclass(slots=True)
class ArchiveListing:
    archive: Path
    format_name: str
    entries: list[ArchiveEntry] = field(default_factory=list)
    solid: bool = False
    locked: bool = False
    recovery_record: bool = False
    headers_encrypted: bool = False
    volume: bool = False
    comment: str = ""  # untrusted
    # Human-readable reasons why the listing may not be trustworthy.
    warnings: list[str] = field(default_factory=list)
    damaged: bool = False  # the list may be incomplete; such an archive is not changed
    name_encoding: str = ""  # the code page the names were read in; "": as stored
    names_not_utf8: bool = False  # another code page may show them better


class ErrorKind(Enum):
    WARNING = auto()
    FATAL = auto()
    CHECKSUM = auto()
    LOCKED = auto()
    WRITE = auto()
    OPEN = auto()
    USAGE = auto()
    WILDCARD = auto()  # a name with * or ? that the engine cannot single out
    ENCODING = auto()  # a name that is not valid UTF-8
    MEMORY = auto()
    CREATE = auto()
    NO_FILES = auto()
    FILTERED_OUT = auto()  # a time filter left nothing to add
    WRONG_PASSWORD = auto()
    PASSWORD_REQUIRED = auto()
    READ = auto()
    BAD_ARCHIVE = auto()
    DELETE = auto()
    LIMIT = auto()
    CANCELLED = auto()
    ENGINE_MISSING = auto()
    TOOL_MISSING = auto()  # 7z or libarchive, which come from the distribution
    UNKNOWN = auto()


class ArchiveError(Exception):
    """Operation failure. ``detail`` is engine output and never holds a password."""

    def __init__(self, kind: ErrorKind, detail: str = "", exit_code: int | None = None) -> None:
        super().__init__(f"{kind.name}: {detail}" if detail else kind.name)
        self.kind = kind
        self.detail = detail
        self.exit_code = exit_code
