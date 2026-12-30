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
    """The choices of WinRAR's archiving dialog that stage 2 offers."""

    ADD_REPLACE = auto()
    ADD_UPDATE = auto()
    FRESHEN = auto()


@dataclass(slots=True)
class CreateOptions:
    archive: Path
    sources: list[Path]
    level: int = 3  # 0 Store, 1 Fastest, 2 Fast, 3 Normal, 4 Good, 5 Best
    dictionary_bytes: int | None = None  # None: engine default
    solid: bool = False
    volume_bytes: int | None = None
    recovery_percent: int | None = None
    update_mode: UpdateMode = UpdateMode.ADD_REPLACE
    test_after: bool = False
    encrypt_names: bool = False
    password: str | None = field(default=None, repr=False)


@dataclass(slots=True)
class ExtractOptions:
    archive: Path
    destination: Path
    # Stored paths exactly as listed; a folder means everything below it. None: all.
    entries: list[str] | None = None
    overwrite: Overwrite = Overwrite.ASK
    keep_broken: bool = False
    password: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Progress:
    """Percentages come from the engine. None means that it has not said."""

    current: str = ""
    file_percent: int | None = None
    total_percent: int | None = None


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

    @property
    def ok(self) -> bool:
        return self.worst is None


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
