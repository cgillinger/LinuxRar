"""One backend for the window, which hands every archive to the one that knows it."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import replace
from functools import reduce
from operator import or_
from pathlib import Path

from day41.backends.base import ArchiveBackend, Capability
from day41.core import formats, volumes
from day41.core.formats import Format
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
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


class Backends:
    """``rar`` first: it is asked first and answers for what nobody recognises."""

    def __init__(self, rar: ArchiveBackend, *others: ArchiveBackend) -> None:
        self._rar = rar
        self._all: Sequence[ArchiveBackend] = (rar, *others)
        self._by_format: dict[str, ArchiveBackend] = {}
        self._named: tuple[str, str] = ("", "")  # the open archive and its code page

    @property
    def capabilities(self) -> Capability:
        return reduce(or_, (backend.capabilities for backend in self._all))

    def abilities(self, format_name: str) -> Capability:
        """Of the backend that listed an archive of this format."""
        return self._by_format.get(format_name, self._rar).abilities(format_name)

    @property
    def creatable(self) -> tuple[Format, ...]:
        found = {kind for backend in self._all for kind in backend.creatable}
        return tuple(kind for kind in formats.CREATABLE if kind in found)

    def forget_engine(self) -> None:
        for backend in self._all:
            backend.forget_engine()

    def outdated_engine(self) -> tuple[int, int] | None:
        return self._rar.outdated_engine()

    def _for(self, archive: Path) -> ArchiveBackend:
        return next((b for b in self._all if b.can_open(archive)), self._rar)

    def can_open(self, archive: Path) -> bool:
        return any(backend.can_open(archive) for backend in self._all)

    def read_names_as(self, archive: Path | None, encoding: str = "") -> None:
        """The code page of the open archive. Listing and extracting it use this."""
        self._named = (os.path.abspath(archive) if archive else "", encoding)

    def _encoding(self, archive: Path) -> str:
        named, encoding = self._named
        return encoding if os.path.abspath(archive) == named else ""

    def _reading(self, archive: Path, encoding: str) -> ArchiveBackend:
        """``_for``, except that rar cannot be told the code page of RAR4 names."""
        if not encoding or not volumes.is_rar4(archive):
            return self._for(archive)
        if volumes.is_volume(archive):
            raise ArchiveError(ErrorKind.ENCODING, "not possible for a RAR 4 volume set")
        return next(b for b in self._all if getattr(b, "reads_rar4", False))

    def list_archive(
        self, archive: Path, password: str | None = None, *, name_encoding: str | None = None
    ) -> ArchiveListing:
        """``name_encoding`` None: what ``read_names_as`` said about this archive."""
        encoding = self._encoding(archive) if name_encoding is None else name_encoding
        backend = self._reading(archive, encoding)
        if encoding:
            listing = backend.list_archive(archive, password, name_encoding=encoding)
        else:
            listing = backend.list_archive(archive, password)
        self._by_format[listing.format_name] = backend
        return listing

    def create(
        self, options: CreateOptions, progress: ProgressCallback, control: JobControl
    ) -> Report:
        if options.archive.exists():
            backend = self._for(options.archive)
            if not backend.can_open(options.archive):
                raise ArchiveError(ErrorKind.CREATE, f"not an archive: {options.archive}")
        else:
            kind = formats.by_name(options.archive.name) or formats.RAR
            backend = next((b for b in self._all if kind in b.creatable), self._rar)
        return backend.create(options, progress, control)

    def extract(
        self,
        options: ExtractOptions,
        progress: ProgressCallback,
        control: JobControl,
        on_conflict: ConflictCallback,
    ) -> Report:
        encoding = options.name_encoding or self._encoding(options.archive)
        if encoding:
            options = replace(options, name_encoding=encoding)
        backend = self._reading(options.archive, encoding)
        return backend.extract(options, progress, control, on_conflict)

    def test(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        return self._for(archive).test(archive, password, progress, control)

    def delete(
        self,
        archive: Path,
        entries: list[str],
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        return self._for(archive).delete(archive, entries, password, progress, control)

    def rename(
        self,
        archive: Path,
        old: str,
        new: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        return self._for(archive).rename(archive, old, new, password, progress, control)

    def set_comment(
        self,
        archive: Path,
        comment: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        return self._for(archive).set_comment(archive, comment, password, progress, control)

    def lock(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        return self._for(archive).lock(archive, password, progress, control)

    # Damaged archives may not be recognised, and only RAR has these.

    def repair(
        self, options: RepairOptions, progress: ProgressCallback, control: JobControl
    ) -> RepairReport | VolumeRepairReport:
        return self._rar.repair(options, progress, control)

    def reconstruct(
        self, volume: Path, password: str | None, progress: ProgressCallback, control: JobControl
    ) -> ReconstructReport:
        return self._rar.reconstruct(volume, password, progress, control)

    def protect(
        self,
        archive: Path,
        percent: int,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        return self._rar.protect(archive, percent, password, progress, control)
