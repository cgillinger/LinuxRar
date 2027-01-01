"""The RAR backend: RARLAB's engine behind the ``ArchiveBackend`` contract."""

from __future__ import annotations

import codecs
import dataclasses
import glob
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from day41.backends.base import Capability
from day41.backends.rar import create, edit, extract, recovery, sfx
from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.common import error_kind as error_kind
from day41.backends.rar.engine import RarEngine, locate, locate_unrar, sfx_module
from day41.backends.rar.job import run_engine
from day41.backends.rar.libarchive_names import NamedEntry, read_names
from day41.backends.rar.listing import ESCAPE, ListingParser, ParsedListing
from day41.backends.rar.member import COMMENT_LIMIT
from day41.backends.rar.sandbox import run
from day41.backends.shared.stage import free_space
from day41.core import volumes
from day41.core.formats import RAR, Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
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
from day41.license.api import LicenseService
from day41.license.service import RarLicense
from day41.process.runner import RunResult

_SIGNATURES = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")
_SFX_PREFIXES = (b"\x7fELF", b"MZ", b"#!")
_SFX_LIMIT = 4 * 1024 * 1024
# Damage the engine can list around: show what is readable, with a warning.
# 6 is a missing volume.
_READABLE_DAMAGE = frozenset({1, 3, 6})


def _explains(rar: ArchiveEntry, other: NamedEntry) -> bool:
    """True if ``other`` can safely be taken as the same entry as ``rar``."""
    if rar.is_dir != other.is_dir:
        return False
    if not rar.is_dir and rar.link_target is None and other.link_target is None:
        if other.size is not None and other.size != rar.size:
            return False
    # A differing name must have a reason: characters rar cannot print as they are.
    return rar.path == other.path or not other.path.isprintable()


def reconcile(entries: list[ArchiveEntry], names: list[NamedEntry]) -> list[ArchiveEntry] | None:
    """Entries with libarchive's names and targets, or ``None`` if they do not line up."""
    if len(entries) != len(names) or not all(map(_explains, entries, names)):
        return None
    return [
        dataclasses.replace(
            entry, path=other.path, link_target=other.link_target or entry.link_target
        )
        for entry, other in zip(entries, names, strict=True)
    ]


def rar_kind(path: Path) -> str:
    """ "rar", "sfx" (a program in front of the archive) or "" for anything else.

    Judged by content. The file is only read, never run."""
    try:
        if not path.is_file():
            return ""
        with path.open("rb") as stream:
            head = stream.read(8)
            if head.startswith(_SIGNATURES):
                return "rar"
            # Self-extracting archives: an executable stub before the signature.
            if not head.startswith(_SFX_PREFIXES):
                return ""
            data = head + stream.read(_SFX_LIMIT)
    except OSError:
        return ""
    return "sfx" if any(signature in data for signature in _SIGNATURES) else ""


class RarBackend:
    def __init__(
        self,
        engine: RarEngine | None = None,
        license: LicenseService | None = None,
        free_space: Callable[[Path], int] = free_space,
    ) -> None:
        self._engine = engine
        self._license = license or RarLicense(lambda: self.engine)
        self._free_space = free_space

    @property
    def engine(self) -> RarEngine:
        """Located on first use. Raises ``ArchiveError`` if there is none."""
        if self._engine is None:
            self._engine = locate()
        return self._engine

    @property
    def capabilities(self) -> Capability:
        """What the engine can do. The license is asked when a job starts."""
        reading = Capability.LIST | Capability.TEST | Capability.EXTRACT
        try:
            writes = self.engine.can_write
        except ArchiveError:
            writes = False
        if not writes:
            return reading
        writing = Capability.CREATE | Capability.UPDATE | Capability.RECOVERY_RECORD
        edit = Capability.EDIT | Capability.COMMENT | Capability.LOCK
        recovery_bits = Capability.REPAIR | Capability.RECOVERY_VOLUMES
        return reading | writing | recovery_bits | edit | Capability.SFX

    def forget_engine(self) -> None:
        self._engine = None

    def outdated_engine(self) -> tuple[int, int] | None:
        try:
            engine = self.engine
        except ArchiveError:
            return None
        return engine.version if engine.outdated else None

    def abilities(self, format_name: str) -> Capability:
        return self.capabilities

    @property
    def creatable(self) -> tuple[Format, ...]:
        return (RAR,) if self.capabilities & Capability.CREATE else ()

    def _reader(self) -> RarEngine:
        """rar while licensed, else the free unrar if there is one (ADR 0004)."""
        engine = self.engine
        if not engine.can_write:
            return engine
        # During the period the key does not matter, so do not spend a process on it.
        if isinstance(self._license, RarLicense) and self._license.period_open():
            return engine
        if self._license.state().licensed:
            return engine
        try:
            return locate_unrar(engine)
        except ArchiveError:
            return engine

    def can_open(self, archive: Path) -> bool:
        return bool(rar_kind(archive))

    def list_archive(
        self,
        archive: Path,
        password: str | None = None,
        *,
        cancel: threading.Event | None = None,
        name_encoding: str = "",  # RAR5 names are UTF-8; RAR4 goes elsewhere (ADR 0013)
    ) -> ArchiveListing:
        """Blocking. A volume set is listed one volume at a time."""
        secret = check_password(password)
        path = archive.absolute()
        try:
            with path.open("rb"):
                pass
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
        self._reject_wildcard(path)

        parser = ListingParser()
        decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
        engine = self._reader()  # once, before two threads need it
        with ThreadPoolExecutor(max_workers=1) as pool:
            # Both passes read the whole archive, so they run side by side. If the
            # first fails, the second meets the same problem and ends as well.
            names = pool.submit(
                self._run, engine, "lb", path, secret, cancel, accept=_READABLE_DAMAGE
            )
            listed = self._run(
                engine,
                "lt",
                path,
                secret,
                cancel,
                lambda data: parser.feed(decoder.decode(data)),
                accept=_READABLE_DAMAGE,
            )
            bare = names.result().stdout if parser.header_found else b""
        parser.feed(decoder.decode(b"", final=True))
        parsed = parser.finish()
        if not parsed.header_found:
            raise ArchiveError(ErrorKind.BAD_ARCHIVE, "not a RAR archive", 0)
        if listed.exit_code != 0 and not parsed.entries:
            raise ArchiveError(ErrorKind.BAD_ARCHIVE, "nothing readable", listed.exit_code)

        printed = bare.decode("utf-8", "surrogateescape").split("\n")[:-1]
        entries, warnings = self._verify(path, parsed, printed, cancel)
        damaged = listed.exit_code not in (0, 6)
        if listed.exit_code == 6:
            warnings.insert(0, "a volume is missing; the list is incomplete")
        elif damaged:
            warnings.insert(0, "the archive is damaged; the list may be incomplete")
        return ArchiveListing(
            archive=archive,
            format_name="RAR",
            entries=entries,
            solid=parsed.solid,
            locked=parsed.locked,
            recovery_record=parsed.recovery_record,
            headers_encrypted=parsed.headers_encrypted,
            volume=parsed.volume,
            comment=self._comment(engine, path, secret, cancel) if parsed.has_comment else "",
            warnings=warnings,
            damaged=damaged,
            names_not_utf8=volumes.is_rar4(path)
            and any("\udc80" <= char <= "\udcff" for e in entries for char in e.path),
        )

    def _comment(
        self,
        engine: RarEngine,
        path: Path,
        secret: bytes | None,
        cancel: threading.Event | None,
    ) -> str:
        """Raw and untrusted, cut at a limit."""
        kept = bytearray()

        def keep(data: bytes) -> None:
            kept.extend(data[: COMMENT_LIMIT - len(kept)])

        argv = [str(engine.path), "cw", "-cfg-", "-idq", "-p" if secret else "-p-", "--", str(path)]
        result = run(argv, stdin=secret, cancel=cancel, on_stdout=keep)
        if result.cancelled:
            raise ArchiveError(ErrorKind.CANCELLED)
        return kept.decode("utf-8", "replace")

    def _verify(
        self,
        path: Path,
        parsed: ParsedListing,
        printed: list[str],
        cancel: threading.Event | None,
    ) -> tuple[list[ArchiveEntry], list[str]]:
        entries = parsed.entries
        warnings = list(parsed.warnings)
        if printed != parsed.printed:
            warnings.append("the engine's two listings disagree; names may be forged")
        escaped = any(
            ESCAPE.search(e.path) or (e.link_target and ESCAPE.search(e.link_target))
            for e in entries
        )
        if not (warnings or escaped or parsed.unknown_fields):
            return entries, warnings
        names = None if parsed.headers_encrypted else read_names(path, cancel)
        if cancel is not None and cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)
        better = None if names is None else reconcile(entries, names)
        if better is not None:
            return better, []
        if escaped:
            warnings.append("some names may show control characters as \\x codes")
        if names is not None:
            warnings.append("a second reader found different entries")
        return entries, warnings

    @staticmethod
    def _reject_wildcard(path: Path) -> None:
        """rar expands * and ? in the archive name and has no way to escape them."""
        name = path.name
        if "*" not in name and "?" not in name:
            return
        pattern = name.replace("[", "[[]")
        if list(glob.glob(pattern, root_dir=path.parent, include_hidden=True)) != [name]:
            raise ArchiveError(ErrorKind.OPEN, "the file name matches other files as a wildcard")

    def _run(
        self,
        engine: RarEngine,
        command: str,
        path: Path,
        secret: bytes | None,
        cancel: threading.Event | None,
        on_stdout: Callable[[bytes], None] | None = None,
        accept: frozenset[int] = frozenset(),
    ) -> RunResult:
        argv = [str(engine.path), command, "-cfg-", "-idc", "-c-", "-v"]
        argv += ["-p" if secret else "-p-", "--", str(path)]
        try:
            result = run(argv, stdin=secret, cancel=cancel, on_stdout=on_stdout, env={"TZ": "UTC"})
        except OSError as error:
            raise ArchiveError(ErrorKind.ENGINE_MISSING, str(error.strerror)) from error
        refused = result.exit_code != 0 and b"Incorrect password" in result.stderr
        if result.cancelled or refused or result.exit_code not in {0, *accept}:
            raise failure(result, secret)
        return result

    def _writer(self) -> RarEngine:
        """rar, for what unrar cannot do."""
        engine = self.engine
        if not engine.can_write:
            raise ArchiveError(ErrorKind.ENGINE_MISSING, "this needs rar")
        return engine

    def create(
        self, options: CreateOptions, progress: ProgressCallback, control: JobControl
    ) -> Report:
        secret = options.password
        return create.create(
            self._writer(),
            options,
            progress,
            control,
            lambda found: self.list_archive(found, secret, cancel=control.cancel),
            self._free_space,
        )

    def _editing(
        self, archive: Path, password: str | None, control: JobControl
    ) -> tuple[RarEngine, Path, bytes | None, Callable[[Path], ArchiveListing]]:
        secret = check_password(password)
        path = self._existing(archive)
        return (
            self._writer(),
            path,
            secret,
            lambda found: self.list_archive(found, password, cancel=control.cancel),
        )

    def delete(
        self,
        archive: Path,
        entries: list[str],
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        engine, path, secret, lister = self._editing(archive, password, control)
        return edit.delete(
            engine, path, entries, secret, lister, self._free_space, progress, control
        )

    def rename(
        self,
        archive: Path,
        old: str,
        new: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        engine, path, secret, lister = self._editing(archive, password, control)
        return edit.rename(
            engine, path, old, new, secret, lister, self._free_space, progress, control
        )

    def set_comment(
        self,
        archive: Path,
        comment: str,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        engine, path, secret, lister = self._editing(archive, password, control)
        return edit.set_comment(
            engine, path, comment, secret, lister, self._free_space, progress, control
        )

    def lock(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        engine, path, secret, lister = self._editing(archive, password, control)
        return edit.lock(engine, path, secret, lister, self._free_space, progress, control)

    def repair(
        self, options: RepairOptions, progress: ProgressCallback, control: JobControl
    ) -> RepairReport | VolumeRepairReport:
        secret = check_password(options.password)
        path = self._existing(options.archive)
        return recovery.repair(
            self._writer(),
            path,
            options,
            secret,
            lambda found: self.list_archive(found, options.password, cancel=control.cancel),
            self._free_space,
            progress,
            control,
        )

    def reconstruct(
        self,
        volume: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> ReconstructReport:
        secret = check_password(password)
        return recovery.reconstruct(
            self._writer(), volume, secret, self._free_space, progress, control
        )

    def protect(
        self,
        archive: Path,
        percent: int,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        secret = check_password(password)
        path = self._existing(archive)
        return recovery.protect(
            self._writer(),
            path,
            percent,
            secret,
            lambda found: self.list_archive(found, password, cancel=control.cancel),
            self._free_space,
            progress,
            control,
        )

    def sfx_state(self, archive: Path) -> bool | None:
        """Whether a RAR archive has an SFX module; None for other files."""
        kind = rar_kind(archive)
        return None if not kind else kind == "sfx"

    def sfx_module(self) -> Path | None:
        return sfx_module()

    def convert_sfx(
        self,
        archive: Path,
        executable: bool,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> sfx.SfxReport:
        engine, path, secret, lister = self._editing(archive, password, control)
        module = sfx_module()
        if module is None:
            raise ArchiveError(ErrorKind.ENGINE_MISSING, "the SFX module default.sfx was not found")
        return sfx.convert(
            engine, path, module, executable, secret, lister, rar_kind, self._free_space,
            progress, control,
        )  # fmt: skip

    def remove_sfx(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> sfx.SfxReport:
        engine, path, secret, lister = self._editing(archive, password, control)
        return sfx.remove(
            engine, path, secret, lister, rar_kind, self._free_space, progress, control
        )

    def _existing(self, archive: Path) -> Path:
        path = archive.absolute()
        try:
            with path.open("rb"):
                pass
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
        self._reject_wildcard(path)
        return path

    def extract(
        self,
        options: ExtractOptions,
        progress: ProgressCallback,
        control: JobControl,
        on_conflict: ConflictCallback,
    ) -> Report:
        path = self._existing(options.archive)
        return extract.extract(
            self._reader(),
            path,
            options,
            progress,
            control,
            on_conflict,
            self._free_space,
        )

    def test(
        self,
        archive: Path,
        password: str | None,
        progress: ProgressCallback,
        control: JobControl,
    ) -> Report:
        secret = check_password(password)
        path = self._existing(archive)
        argv = [str(self._reader().path), "t", "-cfg-", "-idc", "-c-"]
        argv += ["-p" if secret else "-p-", "--", str(path)]
        result, done = run_engine(argv, secret, None, progress, control)
        if result.cancelled or result.exit_code not in (0, 1, 3):
            raise failure(result, secret)
        outcome = report(result, secret)
        outcome.files_done = done
        return outcome
