"""Turn an archive into a self-extractor with RARLAB's Linux module, and back.

The module is merged in front of the archive by the engine ("rar s"). Only an ELF
module is ever used (engine.sfx_module). Nothing is executed: the result is tested
with "rar t" before it is delivered.

Measured with rar 7.30: "s" replaces an existing file of the result's name without
asking, writes nothing for an input that already has a module and still exits 0, and
drops the recovery record and the lock. So the engine works on a copy in a private
folder, and we name and publish the result ourselves.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from day41.backends.rar.common import failure
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.shared.files import rename_new
from day41.backends.shared.swap import private_copy
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import JobControl, ProgressCallback, Report

Lister = Callable[[Path], ArchiveListing]
# What the result must be, asked of the finished file: "sfx" or "rar".
Kind = Callable[[Path], str]


@dataclass(slots=True)
class SfxReport(Report):
    output: Path | None = None


def convert(
    engine: RarEngine,
    archive: Path,
    module: Path,
    executable: bool,
    secret: bytes | None,
    lister: Lister,
    kind: Kind,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> SfxReport:
    """ "name.sfx" beside the archive, which is kept."""
    command = f"s{module.absolute()}"
    return _run(
        engine, archive, command, "rar", "sfx", executable, secret, lister, kind, free,
        progress, control,
    )  # fmt: skip


def remove(
    engine: RarEngine,
    archive: Path,
    secret: bytes | None,
    lister: Lister,
    kind: Kind,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> SfxReport:
    """ "name.rar" beside the self-extractor, which is kept."""
    return _run(
        engine, archive, "s-", "sfx", "rar", False, secret, lister, kind, free,
        progress, control,
    )  # fmt: skip


def _run(
    engine: RarEngine,
    archive: Path,
    command: str,
    source: str,
    result_kind: str,
    executable: bool,
    secret: bytes | None,
    lister: Lister,
    kind: Kind,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> SfxReport:
    if kind(archive) != source:
        raise ArchiveError(
            ErrorKind.USAGE,
            "the archive already has an SFX module"
            if source == "rar"
            else "the archive has no SFX module",
        )
    # Asks for the password of encrypted names before the engine would fail on it.
    listing = lister(archive)
    if listing.volume:
        raise ArchiveError(ErrorKind.USAGE, "volumes cannot be converted")
    if listing.damaged:
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the archive is damaged; repair it first")
    password = "-p" if secret else "-p-"
    with private_copy(archive, control, free, progress, 200, copy=True) as work:
        # Names of our own: rar derives the result's name from the input's.
        given = work.stage / f"in.{source}"
        made = work.stage / f"in.{result_kind}"
        os.rename(work.path, given)
        _engine(engine, [command, "-y"], password, given, secret, work.stage, progress, control)
        if kind(made) != result_kind:
            raise ArchiveError(ErrorKind.FATAL, "the engine wrote no result")
        _engine(engine, ["t"], password, made, secret, work.stage, progress, control)
        # As private as the source; runnable only when asked for, by whoever may read.
        mode = stat.S_IMODE(work.original.stat().st_mode) & 0o666 | 0o600
        if executable:
            mode |= (mode & 0o444) >> 2
        os.chmod(made, mode)
        if control.cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)
        output = _publish(made, work.original.parent, work.original.stem, f".{result_kind}")
    return SfxReport(files_done=1, output=output)


def _engine(
    engine: RarEngine,
    command: list[str],
    password: str,
    archive: Path,
    secret: bytes | None,
    cwd: Path,
    progress: ProgressCallback,
    control: JobControl,
) -> None:
    argv = [str(engine.path), *command, "-cfg-", "-idc", "-c-", password, "--", str(archive)]
    result, _ = run_engine(argv, secret, cwd, progress, control)
    if result.cancelled or result.exit_code != 0:
        raise failure(result, secret)


def _publish(source: Path, folder: Path, stem: str, suffix: str) -> Path:
    """Move to "name.sfx", or "name-1.sfx" and so on. Never overwrites."""
    for number in count():
        target = folder / f"{stem}{f'-{number}' if number else ''}{suffix}"
        try:
            rename_new(source, target)
        except FileExistsError:
            continue
        except OSError as error:
            raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target}") from error
        return target
    raise AssertionError  # count() does not end
