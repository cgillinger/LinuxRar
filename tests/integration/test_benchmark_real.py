"""The benchmark with the real rar."""

from pathlib import Path

import pytest

from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import locate
from day41.core import benchmark
from day41.core.models import ArchiveError
from day41.core.operations import JobControl, Progress

pytestmark = pytest.mark.engine


def test_a_run_completes_and_leaves_nothing(tmp_path: Path) -> None:
    try:
        engine = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not engine.can_write:
        pytest.skip("only unrar found; this test needs rar")
    folder = tmp_path / "work"
    folder.mkdir()
    seen: list[Progress] = []
    result = benchmark.measure(RarBackend(), folder, 2, 3, seen.append, JobControl())
    assert result.engine == "RAR"
    assert result.version
    assert result.threads == 2
    assert 0 < result.ratio < 1
    assert result.compress_speed > 0
    assert result.test_speed > 0
    assert {p.current for p in seen} == {"prepare", "compress", "test"}
    assert not folder.exists()
