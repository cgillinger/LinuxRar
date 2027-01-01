"""Staged extraction (ADR 0005).

The engine extracts into a private folder inside the destination. Only then is it
compared with what exists: first every conflict is decided, then files and folders
are moved, then links, then folder times. Nothing below the destination is ever
reached through a symbolic link.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from itertools import count
from pathlib import Path

from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.rar.sandbox import run
from day41.backends.shared.stage import deliver, free_space, staging, stored_name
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
    """The archive, or all volumes from the first one. Empty if this is a later one."""
    found = re.fullmatch(r"(.+\.part)(\d+)(\.rar)", archive.name, re.IGNORECASE)
    if found is None:
        return [archive, *_old_style_volumes(archive)]
    if int(found[2]) != 1:
        return []
    volumes: list[Path] = []
    for number in count(1):
        path = archive.with_name(f"{found[1]}{number:0{len(found[2])}}{found[3]}")
        if not path.is_file():
            break
        volumes.append(path)
    return volumes


def _old_style_volumes(archive: Path) -> list[Path]:
    """``name.r00``, ``name.r01``, … beside ``name.rar``, if that is a volume that
    uses these names. Else they are left from something else. The stem must match
    exactly: another spelling is another file."""
    if archive.suffix.lower() != ".rar" or not _is_rar4_volume(archive):
        return []
    pattern = re.compile(re.escape(archive.stem) + r"\.(?i:r\d\d)")
    return sorted(
        path for path in archive.parent.iterdir() if pattern.fullmatch(path.name) and path.is_file()
    )


def _is_rar4_volume(archive: Path) -> bool:
    """Only the format before RAR5 names volumes ``.rNN``."""
    try:
        with archive.open("rb") as stream:
            head = stream.read(14)
    except OSError:
        return False
    # The signature, then the main header: CRC (2), type (1), flags (2), size (2).
    return (
        len(head) == 14
        and head.startswith(b"Rar!\x1a\x07\x00")
        and head[9] == 0x73
        and bool(int.from_bytes(head[10:12], "little") & 0x0001)  # MHD_VOLUME
    )
