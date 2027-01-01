"""The last step of a job: what may be deleted, once that is certainly safe."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from day41.backends.shared.after import Snapshot, remove_sources
from day41.core.models import ArchiveListing, ErrorKind
from day41.core.operations import AfterArchiving, CreateOptions, ExtractMode, ExtractOptions, Report


def delete_archive(
    options: ExtractOptions,
    archive: Path,
    listing: ArchiveListing,
    outcome: Report,
    parts: Sequence[Path] = (),
) -> None:
    """Only when everything in it has certainly been written out. ``parts``: all files
    of a volume set; without them a set is kept."""
    files = sum(not entry.is_dir for entry in listing.entries)
    certain = (
        options.entries is None
        and options.mode is ExtractMode.ALL
        and not options.base
        and outcome.ok
        and not outcome.problems
        and not outcome.files_skipped
        and not listing.warnings
        and (not listing.volume or bool(parts))
        and files == outcome.files_done
    )
    if certain:
        for path in parts or (archive,):
            os.unlink(path)
        return
    outcome.problems.append("the archive was kept: not everything was certainly extracted")
    outcome.worst = outcome.worst or ErrorKind.WARNING


def delete_sources(
    options: CreateOptions,
    before: Snapshot,
    stored: dict[str, str],
    listing: ArchiveListing,
    outcome: Report,
    precision_ns: int,
) -> None:
    """After a tested job without any problem. ``precision_ns`` is what the format keeps."""
    if not outcome.ok or outcome.problems:
        outcome.problems.append("the sources were kept: the job had problems")
        outcome.worst = outcome.worst or ErrorKind.WARNING
        return
    wipe = options.after is AfterArchiving.WIPE
    kept = remove_sources(before, stored, listing.entries, wipe, True, precision_ns)
    if kept:
        outcome.problems += kept[:50]
        outcome.worst = ErrorKind.WARNING
