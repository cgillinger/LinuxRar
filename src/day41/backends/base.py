"""The contract every archive backend fulfils."""

from __future__ import annotations

from enum import Flag, auto
from pathlib import Path
from typing import Protocol

from day41.core.models import ArchiveListing
from day41.core.operations import (
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    ProgressCallback,
    ReconstructReport,
    RepairOptions,
    RepairReport,
    Report,
)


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

    # The operations below block too. They raise ``ArchiveError`` when the job as a
    # whole fails or is cancelled, and report trouble with single files in ``Report``.

    def create(
        self, options: CreateOptions, progress: ProgressCallback, control: JobControl
    ) -> Report:
        """Create an archive or add to an existing one."""
        ...

    def extract(
        self,
        options: ExtractOptions,
        progress: ProgressCallback,
        control: JobControl,
        on_conflict: ConflictCallback,
    ) -> Report: ...

    def test(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report: ...

    def repair(
        self, options: RepairOptions, progress: ProgressCallback, control: JobControl
    ) -> RepairReport:
        """Write a repaired copy. The original is never changed."""
        ...

    def reconstruct(
        self,
        volume: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> ReconstructReport:
        """Rebuild missing and damaged volumes from recovery volumes."""
        ...

    def protect(
        self,
        archive: Path,
        percent: int,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """Add a recovery record to an existing archive."""
        ...
