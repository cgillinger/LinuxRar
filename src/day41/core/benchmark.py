"""Day 41's own benchmark of the installed engine. No Qt here.

``rar`` for Linux has no benchmark command, so this times an ordinary job on data
that is the same on every machine. The figures cannot be compared with WinRAR's.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from day41.backends.base import ArchiveBackend
from day41.backends.shared.files import remove_tree
from day41.core.formats import RAR, SEVEN_ZIP, ZIP, Format
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    CreateOptions,
    JobControl,
    Progress,
    ProgressCallback,
    Report,
)

FILES = 16
DATA_BYTES = 32 * 1024 * 1024
# Of every file; the rest is structured binary.
_TEXT_SHARE = 0.4
_RANDOM_SHARE = 0.2
_SEED = b"day41-benchmark-1"
# The first of these that can be created is measured.
_FORMATS = (RAR, SEVEN_ZIP, ZIP)

# The phases, with the part of the total bar where each begins and ends.
PREPARE, COMPRESS, TEST = "prepare", "compress", "test"
_PARTS = {PREPARE: (0, 10), COMPRESS: (10, 80), TEST: (80, 100)}


@dataclass(frozen=True, slots=True)
class Result:
    engine: str
    version: str
    threads: int  # what compression was given; testing takes the engine's default
    level: int
    data_bytes: int
    archive_bytes: int
    compress_seconds: float
    test_seconds: float

    @property
    def compress_speed(self) -> float:
        return speed(self.data_bytes, self.compress_seconds)

    @property
    def test_speed(self) -> float:
        return speed(self.data_bytes, self.test_seconds)

    @property
    def ratio(self) -> float:
        """The archive's size as a share of the data."""
        return self.archive_bytes / self.data_bytes

    @property
    def seconds(self) -> float:
        return self.compress_seconds + self.test_seconds


def speed(size: int, seconds: float) -> float:
    """In MB/s, of a million bytes. Speeds are always of the unpacked data."""
    return size / 1_000_000 / max(seconds, 1e-9)


def cores() -> int:
    return os.process_cpu_count() or 1


def thread_choices() -> list[int]:
    """One, half and all cores; ``rar`` takes at most 64."""
    every = min(cores(), 64)
    return sorted({1, max(every // 2, 1), every})


def chosen_format(backend: ArchiveBackend) -> Format:
    for kind in _FORMATS:
        if kind in backend.creatable:
            return kind
    raise ArchiveError(ErrorKind.ENGINE_MISSING, "nothing can create an archive")


def _stream(label: str, size: int) -> bytes:
    """The same bytes on every machine and Python version."""
    return hashlib.shake_256(_SEED + label.encode()).digest(size)


def _words() -> list[bytes]:
    raw = _stream("words", 2000 * 9)
    found = []
    for start in range(0, len(raw), 9):
        length = 2 + raw[start] % 7
        found.append(bytes(97 + value % 26 for value in raw[start + 1 : start + 1 + length]))
    return found


def _text(label: str, size: int, words: list[bytes]) -> bytes:
    count = size // 3 + 1  # the shortest word with its space
    numbers = struct.unpack(f"<{count}H", _stream(label, count * 2))
    # Squared, so that some words are far more common than others.
    picked = (words[(n * n >> 16) * len(words) >> 16] for n in numbers)
    return b" ".join(picked)[:size]


def _records(label: str, size: int) -> bytes:
    """Fixed-size records: a counter, constant fields and a few that vary."""
    count = size // 32 + 1
    varying = _stream(label, count * 2)
    record = struct.Struct("<I8sHH16s")
    return b"".join(
        record.pack(
            i,
            b"DAY41REC",
            varying[2 * i] % 16,
            varying[2 * i + 1],
            bytes([i % 7]) * 16,
        )
        for i in range(count)
    )[:size]


def write_data(folder: Path, control: JobControl | None = None) -> list[Path]:
    """Write the test set into an existing folder."""
    words = _words()
    size = DATA_BYTES // FILES
    text, random = int(size * _TEXT_SHARE), int(size * _RANDOM_SHARE)
    made = []
    for number in range(FILES):
        if control is not None and control.cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)
        path = folder / f"data{number:02}.bin"
        path.write_bytes(
            _text(f"text{number}", text, words)
            + _records(f"records{number}", size - text - random)
            + _stream(f"random{number}", random)
        )
        made.append(path)
    return made


def engine_name(kind: Format) -> str:
    return {RAR.name: "RAR", SEVEN_ZIP.name: "7-Zip"}.get(kind.name, "ZIP (libarchive)")


def engine_version(kind: Format) -> str:
    """Blocking. Empty when it cannot be found out."""
    try:
        if kind is RAR:
            from day41.backends.rar.engine import locate

            major, minor = locate().version
            return f"{major}.{minor:02}"
        if kind is SEVEN_ZIP:
            from day41.process.runner import run

            program = shutil.which("7z") or shutil.which("7zz")
            if program is None:
                return ""
            found = re.search(rb"7-Zip[^\n]*?(\d+\.\d+)", run([program]).stdout)
            return found[1].decode() if found else ""
        library = ctypes.CDLL("libarchive.so.13")
        library.archive_version_string.restype = ctypes.c_char_p
        return str(library.archive_version_string().decode()).removeprefix("libarchive ")
    except (ArchiveError, OSError):
        return ""


class _Stopwatch:
    """Wall time without the time the job was paused."""

    def __init__(self, control: JobControl) -> None:
        self._control = control
        self._done = threading.Event()
        self._paused = 0.0
        self.seconds = 0.0

    def __enter__(self) -> _Stopwatch:
        self._watcher = threading.Thread(target=self._watch, daemon=True)
        self._watcher.start()
        self._began = time.perf_counter()
        return self

    def __exit__(self, *_: object) -> None:
        ended = time.perf_counter()
        self._done.set()
        self._watcher.join()
        self.seconds = max(ended - self._began - self._paused, 0.0)

    def _watch(self) -> None:
        last = time.perf_counter()
        while not self._done.wait(0.01):
            now = time.perf_counter()
            if self._control.paused:
                self._paused += now - last
            last = now


def _check(report: Report) -> None:
    """A figure for a job that had trouble would mean nothing."""
    if report.worst is not None or report.problems:
        raise ArchiveError(report.worst or ErrorKind.UNKNOWN, "; ".join(report.problems))


def measure(
    backend: ArchiveBackend,
    folder: Path,
    threads: int,
    level: int,
    progress: ProgressCallback,
    control: JobControl,
    names: Callable[[str], str] = str,
) -> Result:
    """Blocking. Works only inside ``folder``, which is removed afterwards.

    ``names`` gives the text shown for a phase."""

    def phase(name: str) -> ProgressCallback:
        begin, end = _PARTS[name]

        def say(value: Progress) -> None:
            percent = value.total_percent
            if percent is not None:
                percent = begin + percent * (end - begin) // 100
            progress(replace(value, current=names(name), total_percent=percent))

        say(Progress(total_percent=0))
        return say

    try:
        kind = chosen_format(backend)
        phase(PREPARE)
        data = folder / "data"
        data.mkdir()
        files = write_data(data, control)
        archive = folder / f"benchmark{kind.suffix}"
        options = CreateOptions(archive, files, level=level, threads=threads)
        say = phase(COMPRESS)
        with _Stopwatch(control) as compressing:
            _check(backend.create(options, say, control))
        archive_bytes = archive.stat().st_size
        say = phase(TEST)
        with _Stopwatch(control) as testing:
            _check(backend.test(archive, None, say, control))
        return Result(
            engine=engine_name(kind),
            version=engine_version(kind),
            # libarchive's deflate uses one thread whatever it is told.
            threads=1 if kind is ZIP else threads,
            level=level,
            data_bytes=sum(path.stat().st_size for path in files),
            archive_bytes=archive_bytes,
            compress_seconds=compressing.seconds,
            test_seconds=testing.seconds,
        )
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, str(error.strerror)) from error
    finally:
        remove_tree(folder)
