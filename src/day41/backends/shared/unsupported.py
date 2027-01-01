"""Refusals for formats without recovery records and locks. The UI does not offer them."""

from __future__ import annotations

from pathlib import Path

from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    JobControl,
    ProgressCallback,
    ReconstructReport,
    RepairOptions,
    RepairReport,
    Report,
)


def _only_rar() -> ArchiveError:
    return ArchiveError(ErrorKind.USAGE, "only RAR archives have this")


class NoRecovery:
    def forget_engine(self) -> None:
        pass

    def outdated_engine(self) -> tuple[int, int] | None:
        return None  # only the rar engine is version checked

    def repair(
        self, options: RepairOptions, progress: ProgressCallback, control: JobControl
    ) -> RepairReport:
        raise _only_rar()

    def reconstruct(
        self, volume: Path, password: str | None, progress: ProgressCallback, control: JobControl
    ) -> ReconstructReport:
        raise _only_rar()

    def protect(
        self,
        archive: Path,
        percent: int,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        raise _only_rar()

    def lock(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        raise _only_rar()

    def sfx_state(self, archive: Path) -> bool | None:
        return None

    def sfx_module(self) -> Path | None:
        return None

    def convert_sfx(
        self,
        archive: Path,
        executable: bool,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        raise _only_rar()

    def remove_sfx(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        raise _only_rar()
