"""The contract every archive backend fulfils."""

from __future__ import annotations

from enum import Flag, auto
from pathlib import Path
from typing import Protocol

from day41.core.formats import Format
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
    VolumeRepairReport,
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
    EDIT = auto()  # delete and rename
    COMMENT = auto()  # set the archive comment
    LOCK = auto()
    SFX = auto()  # add and remove the module of a self-extracting archive


class ArchiveBackend(Protocol):
    @property
    def capabilities(self) -> Capability:
        """What can be done with some archive."""
        ...

    def abilities(self, format_name: str) -> Capability:
        """What can be done with an archive that ``list_archive`` gave this format."""
        ...

    @property
    def creatable(self) -> tuple[Format, ...]:
        """The formats that can be created now, the preferred one first."""
        ...

    def forget_engine(self) -> None:
        """Look for the engine again next time; one has just been installed."""
        ...

    def outdated_engine(self) -> tuple[int, int] | None:
        """The version of an installed engine that lacks known security fixes.

        None when there is nothing to warn about. May block; call from a worker thread.
        """
        ...

    def can_open(self, archive: Path) -> bool:
        """Decide from file content, not from the extension."""
        ...

    def list_archive(
        self, archive: Path, password: str | None = None, *, name_encoding: str = ""
    ) -> ArchiveListing:
        """Blocking. Call from a worker thread. Raises ``ArchiveError``.

        ``name_encoding`` is for names that are not stored as Unicode (ADR 0013)."""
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
    ) -> RepairReport | VolumeRepairReport:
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

    # Editing works on the archive itself. It is left as it was if the job fails or
    # is cancelled. Locked archives raise LOCKED.

    def delete(
        self,
        archive: Path,
        entries: list[str],
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """Stored paths exactly as listed; a folder means everything below it."""
        ...

    def rename(
        self,
        archive: Path,
        old: str,
        new: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """Rename one item; a folder takes everything below it along."""
        ...

    def set_comment(
        self,
        archive: Path,
        comment: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """An empty comment removes it."""
        ...

    def lock(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """Prevent all further changes. Cannot be undone."""
        ...

    # Self-extracting archives. Only RAR has these; the source file is always kept.

    def sfx_state(self, archive: Path) -> bool | None:
        """Blocking. Whether a RAR archive has an SFX module; None for other files."""
        ...

    def sfx_module(self) -> Path | None:
        """The Linux module that ``convert_sfx`` would use."""
        ...

    def convert_sfx(
        self,
        archive: Path,
        executable: bool,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """Write a self-extracting copy."""
        ...

    def remove_sfx(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        """Write a copy without the module."""
        ...
