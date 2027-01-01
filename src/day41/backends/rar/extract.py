"""Staged extraction (ADR 0005).

The engine extracts into a private folder inside the destination. Only then is it
compared with what exists: first every conflict is decided, then files and folders
are moved, then links, then folder times. Nothing below the destination is ever
reached through a symbolic link.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.rar.sandbox import run
from day41.backends.shared.stage import deliver, free_space, staging, stored_name
from day41.core import volumes
from day41.core.metadata import MEMBER_NAME
from day41.core.models import ErrorKind
from day41.core.operations import (
    ConflictCallback,
    ExtractMode,
    ExtractOptions,
    JobControl,
    ProgressCallback,
    Report,
)

# Per-item trouble: what could be extracted is still delivered.
_DELIVERED = frozenset({0, 1, 3, 9})


def _arguments(entries: list[str]) -> list[str]:
    """Names to hand to the engine. Empty means: extract all and filter afterwards.

    The engine reads * and ? as wildcards, and a trailing slash as the destination.
    Filtering the staging folder is what decides; this only saves work.
    """
    names = [entry.rstrip("/") for entry in entries]
    plain = all(
        name.isprintable() and not set(name) & set("*?\\") and name == stored_name(name)
        for name in names
    )
    size = sum(len(os.fsencode(name)) + 9 for name in names if name.isprintable())
    return names if plain and all(names) and size < 100_000 else []


def extract(
    engine: RarEngine,
    archive: Path,
    options: ExtractOptions,
    progress: ProgressCallback,
    control: JobControl,
    on_conflict: ConflictCallback,
    free: Callable[[Path], int] = free_space,
) -> Report:
    secret = check_password(options.password)
    with staging(options) as (stage, destination):
        argv = [str(engine.path), "x", "-cfg-", "-idc", "-c-", "-o+"]
        argv.append(f"-limd{max(free(stage), 1)}b")
        if options.keep_broken:
            argv.append("-kb")
        argv.append("-p" if secret else "-p-")
        names = [] if options.entries is None else _arguments(options.entries)
        if names and options.restore_linux_metadata:
            names.append(MEMBER_NAME)
        if options.restore_owner:
            argv.append("-ow")
        if not options.restore_mtime:
            argv.append("-tsm-")
        argv += ["-@", "--", str(archive), *names]
        result, _ = run_engine(argv, secret, stage, progress, control)
        if result.cancelled or result.exit_code not in _DELIVERED:
            raise failure(result, secret)
        outcome = report(result, secret)
        deliver(stage, destination, options, on_conflict, outcome, control)
        if options.delete_archive:
            _delete_archive(engine, archive, options, secret, outcome, control)
        return outcome


def _delete_archive(
    engine: RarEngine,
    archive: Path,
    options: ExtractOptions,
    secret: bytes | None,
    outcome: Report,
    control: JobControl,
) -> None:
    """Only when everything in it has certainly been written out."""
    argv = [str(engine.path), "lb", "-cfg-", "-v", "-p" if secret else "-p-", "--", str(archive)]
    listed = run(argv, stdin=secret, cancel=control.cancel)
    kinds = [
        options.entries is None,
        options.mode is ExtractMode.ALL,
        not options.base,
        outcome.ok,
        not outcome.problems,
        not outcome.files_skipped,
        listed.exit_code == 0,
    ]
    names = set(listed.stdout.split(b"\n")) - {b"", MEMBER_NAME.encode()}
    volumes = _volumes(archive)
    if not all(kinds) or not volumes or len(names) < outcome.files_done:
        outcome.problems.append("the archive was kept: not everything was certainly extracted")
        outcome.worst = outcome.worst or ErrorKind.WARNING
        return
    for volume in volumes:
        os.unlink(volume)


def _volumes(archive: Path) -> list[Path]:
    """The archive, or all volumes from the first one. Empty if this is a later one.

    Other files are only taken along when the archive's own header says that it is a
    volume: a stray ``x.r00`` beside a plain ``x.rar`` belongs to something else.
    """
    given = volumes.parse(archive.name)
    if given is None:
        return [archive]
    if given.number != 1:
        return []
    if volumes.is_volume(archive) is not True:
        return [archive]
    others = [path for path in volumes.members(archive) if path != archive and path.is_file()]
    return [archive, *sorted(others)]
