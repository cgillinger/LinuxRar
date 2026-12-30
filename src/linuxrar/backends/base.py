"""The contract every archive backend fulfils."""

from __future__ import annotations

from enum import Flag, auto
from pathlib import Path
from typing import Protocol

from linuxrar.core.models import ArchiveListing


class Capability(Flag):
    """What a backend can do. The UI only offers what is reported here."""

    NONE = 0
    LIST = auto()
    TEST = auto()
    EXTRACT = auto()
    CREATE = auto()
    UPDATE = auto()
    REPAIR = auto()
    RECOVERY_RECORD = auto()
    RECOVERY_VOLUMES = auto()


class ArchiveBackend(Protocol):
    @property
    def capabilities(self) -> Capability: ...

    def can_open(self, archive: Path) -> bool:
        """Decide from file content, not from the extension."""
        ...

    def list_archive(self, archive: Path, password: str | None = None) -> ArchiveListing:
        """Blocking. Call from a worker thread. Raises ``ArchiveError``."""
        ...
