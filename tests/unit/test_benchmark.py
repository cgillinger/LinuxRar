"""The benchmark's data set and its arithmetic."""

import hashlib
import time
from pathlib import Path

import pytest

from day41.core import benchmark
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import JobControl


def digest(folder: Path) -> str:
    folder.mkdir()
    found = hashlib.sha256()
    for path in benchmark.write_data(folder):
        found.update(path.name.encode() + path.read_bytes())
    return found.hexdigest()


def test_the_data_is_the_same_every_time(tmp_path: Path) -> None:
    assert digest(tmp_path / "a") == digest(tmp_path / "b")
    sizes = [p.stat().st_size for p in (tmp_path / "a").iterdir()]
    assert len(sizes) == 16
    assert sum(sizes) == 32 * 1024 * 1024


def test_cancelled_while_the_data_is_written(tmp_path: Path) -> None:
    control = JobControl()
    control.stop()
    with pytest.raises(ArchiveError) as caught:
        benchmark.write_data(tmp_path, control)
    assert caught.value.kind is ErrorKind.CANCELLED


def test_speeds_and_ratio() -> None:
    result = benchmark.Result("RAR", "7.12", 4, 3, 20_000_000, 5_000_000, 2.0, 0.5)
    assert result.compress_speed == 10.0
    assert result.test_speed == 40.0
    assert result.ratio == 0.25
    assert result.seconds == 2.5


def test_thread_choices(monkeypatch: pytest.MonkeyPatch) -> None:
    for count, choices in ((1, [1]), (2, [1, 2]), (12, [1, 6, 12]), (128, [1, 32, 64])):
        monkeypatch.setattr(benchmark, "cores", lambda count=count: count)
        assert benchmark.thread_choices() == choices


def test_time_paused_is_not_measured() -> None:
    control = JobControl()
    with benchmark._Stopwatch(control) as watch:
        control.pause()
        time.sleep(0.5)
        control.resume()
    assert watch.seconds < 0.25
