"""What the user can ask for, and what comes back. No Qt imports here."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

from day41.core.models import ErrorKind


class Overwrite(Enum):
    ASK = auto()
    REPLACE = auto()
    SKIP = auto()
    RENAME = auto()


class UpdateMode(Enum):
    """The choices of WinRAR's archiving dialog."""

    ADD_REPLACE = auto()
    ADD_UPDATE = auto()
    FRESHEN = auto()
    SKIP_EXISTING = auto()
    SYNCHRONIZE = auto()  # also removes what is no longer among the sources
    ASK = auto()  # the window turns it into other modes; no engine is given it


class PathMode(Enum):
    RELATIVE = auto()
    FULL = auto()
    NONE = auto()  # file names only


class AfterArchiving(Enum):
    """What happens to the sources, only after a job without any problem."""

    KEEP = auto()
    DELETE = auto()
    WIPE = auto()


class ExtractMode(Enum):
    ALL = auto()
    UPDATE = auto()  # missing files and files older than the archived ones
    FRESHEN = auto()  # only files that exist and are older


@dataclass(slots=True)
class CreateOptions:
    archive: Path
    sources: list[Path]
    level: int = 3  # 0 Store, 1 Fastest, 2 Fast, 3 Normal, 4 Good, 5 Best
    dictionary_bytes: int | None = None  # None: engine default
    solid: bool = False
    volume_bytes: int | None = None
    recovery_percent: int | None = None
    recovery_volumes: int | None = None  # only together with volume_bytes
    update_mode: UpdateMode = UpdateMode.ADD_REPLACE
    test_after: bool = False
    encrypt_names: bool = False
    password: str | None = field(default=None, repr=False)
    exclude: list[str] = field(default_factory=list)  # masks, as for "-x"
    store_only: list[str] = field(default_factory=list)  # masks, as for "-ms"
    path_mode: PathMode = PathMode.RELATIVE
    after: AfterArchiving = AfterArchiving.KEEP
    comment: str | None = None  # None: leave as it is
    store_mtime: bool = True
    store_ctime: bool = False
    store_atime: bool = False
    preserve_atime: bool = False  # of the sources
    newer_than_ns: int | None = None  # by modification time
    older_than_ns: int | None = None
    # RAR only: a period before now such as "15d" or "2h30m", by modification time.
    newer_than: str | None = None
    older_than: str | None = None
    whole_seconds: bool = False  # RAR only: store times with 1 second precision
    keep_archive_time: bool = False  # RAR only; excludes newest_archive_time
    newest_archive_time: bool = False  # RAR only: the time of the newest file in it
    keep_versions: int | None = None  # 0: all earlier versions
    quick_open: bool | None = None  # None: engine default, True: all files, False: none
    blake2: bool = False
    identical_as_references: bool = False
    hard_links: bool = False
    follow_symlinks: bool = False
    store_owner: bool = False
    threads: int | None = None
    long_range: bool | None = None  # None: engine decides
    keep_linux_metadata: bool = False  # ADR 0007
    into: str = ""  # folder inside the archive that receives the sources
    # Only these of the files below the sources are added to an existing archive,
    # under the names they would have with all of them. None: everything.
    members: list[str] | None = None  # paths as the sources walk gives them


@dataclass(slots=True)
class ExtractOptions:
    archive: Path
    destination: Path
    # Stored paths exactly as listed; a folder means everything below it. None: all.
    entries: list[str] | None = None
    overwrite: Overwrite = Overwrite.ASK
    keep_broken: bool = False
    password: str | None = field(default=None, repr=False)
    mode: ExtractMode = ExtractMode.ALL
    path_mode: PathMode = PathMode.FULL  # FULL: stored paths, NONE: names only
    # RELATIVE: this stored folder is removed from the front of every path.
    base: str = ""
    delete_archive: bool = False  # all volumes, only after a job without any problem
    restore_mtime: bool = True
    restore_owner: bool = False
    restore_linux_metadata: bool = True  # ADR 0007
    name_encoding: str = ""  # for names that are not stored as Unicode (ADR 0013)
    skip_masks: list[str] = field(default_factory=list)  # file names left out


@dataclass(frozen=True, slots=True)
class Progress:
    """Percentages come from the engine, or from Day 41 while it copies the archive.
    None means that nothing has been said."""

    current: str = ""
    file_percent: int | None = None
    total_percent: int | None = None
    copying: bool = False  # Day 41 copies the archive before changing the copy
    unknown: bool = False  # work goes on, but the engine may never give a percentage


@dataclass(frozen=True, slots=True)
class Conflict:
    """A file about to be extracted onto one that already exists."""

    target: Path
    existing_size: int
    existing_mtime_ns: int
    new_size: int
    new_mtime_ns: int


@dataclass(frozen=True, slots=True)
class Decision:
    action: Overwrite  # never ASK
    apply_to_all: bool = False


@dataclass(slots=True)
class Report:
    """Outcome of a finished job. Failure to finish raises ``ArchiveError``."""

    files_done: int = 0
    files_skipped: int = 0
    # Per-item trouble in plain engine words, such as a bad checksum or a refused link.
    problems: list[str] = field(default_factory=list)
    # Worst per-item error, None if everything went well.
    worst: ErrorKind | None = None
    # Of the skipped files, those that ``skip_masks`` left out.
    excluded: int = field(default=0, kw_only=True)

    @property
    def ok(self) -> bool:
        return self.worst is None


class RepairResult(Enum):
    """What the repaired archive is worth. Decided by testing it, not by engine text."""

    COMPLETE = auto()  # every file in it tests fine and nothing is known to be missing
    PARTIAL = auto()  # some files are damaged or lost
    NOTHING = auto()  # nothing usable came out; no archive is left behind


@dataclass(slots=True)
class RepairOptions:
    archive: Path
    destination: Path  # folder for the repaired copy; the original is never changed
    password: str | None = field(default=None, repr=False)


@dataclass(slots=True)
class RepairReport(Report):
    result: RepairResult = RepairResult.NOTHING
    output: Path | None = None
    had_recovery_record: bool = False
    blocks_recovered: int = 0
    # Stored names, for display. ``lost`` were listed before the repair and are gone.
    intact: list[str] = field(default_factory=list)
    damaged: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)


@dataclass(slots=True)
class VolumeRepairReport(Report):
    """A volume set repaired one volume at a time. The originals are not changed."""

    total: int = 0  # volumes on disk
    repaired: list[str] = field(default_factory=list)  # names of the damaged volumes
    outputs: list[Path] = field(default_factory=list)  # their repaired copies
    failed: list[str] = field(default_factory=list)
    unprotected: list[str] = field(default_factory=list)  # no recovery record
    missing: str = ""  # the first volume that is not there
    complete: bool = False  # the set, with the copies in place, tests fine


@dataclass(slots=True)
class ReconstructReport(Report):
    """``restored`` are new or replaced volumes; ``set_aside`` the damaged originals."""

    restored: list[Path] = field(default_factory=list)
    set_aside: list[Path] = field(default_factory=list)
    complete: bool = False  # the whole set tests fine afterwards


class JobControl:
    """Shared by the worker and the UI thread. Pausing stops the engine process."""

    def __init__(self) -> None:
        self.cancel = threading.Event()
        self._running = threading.Event()
        self._running.set()

    def pause(self) -> None:
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def stop(self) -> None:
        """Cancel, also when paused."""
        self.cancel.set()
        self._running.set()


ProgressCallback = Callable[[Progress], None]
# Called in the worker; blocks until the user has chosen. None cancels the job.
ConflictCallback = Callable[[Conflict], Decision | None]
