from datetime import datetime
from pathlib import Path

import pytest

from day41.backends.rar.create import _switches
from day41.core.models import ArchiveError
from day41.core.operations import CreateOptions


@pytest.mark.parametrize(
    ("long_range", "level", "expected"),
    [
        (None, 3, []),
        (True, 3, ["-mcl+"]),
        (False, 5, ["-mcl-"]),
        (True, 0, []),
    ],
)
def test_long_range_search_switch(long_range: bool | None, level: int, expected: list[str]) -> None:
    options = CreateOptions(Path("a.rar"), [], level=level, long_range=long_range)
    assert [s for s in _switches(options, None) if s.startswith("-mc")] == expected


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, []),
        ({"newer_than": "15d"}, ["-tn15d"]),
        ({"older_than": "2h30m"}, ["-to2h30m"]),
        ({"newer_than": "90s", "older_than": "1d"}, ["-tn90s", "-to1d"]),
        ({"whole_seconds": True}, ["-tsm1"]),
        (
            {"whole_seconds": True, "store_ctime": True, "store_atime": True},
            ["-tsm1", "-tsc1", "-tsa1"],
        ),
        ({"store_ctime": True, "store_atime": True}, ["-tsc", "-tsa"]),
        ({"whole_seconds": True, "store_mtime": False}, ["-tsm-"]),
        ({"keep_archive_time": True}, ["-tk"]),
        ({"newest_archive_time": True}, ["-tl"]),
    ],
)
def test_time_switches(changes: dict[str, object], expected: list[str]) -> None:
    options = CreateOptions(Path("a.rar"), [], **changes)  # type: ignore[arg-type]
    assert [s for s in _switches(options, None) if s.startswith("-t")] == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"newer_than": ""},
        {"newer_than": "15"},
        {"older_than": "1m2h"},
        {"older_than": "1d -df"},
        {"keep_archive_time": True, "newest_archive_time": True},
    ],
)
def test_time_switches_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ArchiveError):
        _switches(CreateOptions(Path("a.rar"), [], **changes), None)  # type: ignore[arg-type]


@pytest.mark.parametrize(("field", "switch"), [("newer_than_ns", "-ta"), ("older_than_ns", "-tb")])
def test_date_filter_switches(field: str, switch: str) -> None:
    stamp = int(datetime(2020, 3, 4, 5, 6, 7).timestamp()) * 1_000_000_000
    options = CreateOptions(Path("a.rar"), [], **{field: stamp})  # type: ignore[arg-type]
    assert f"{switch}20200304050607" in _switches(options, None)
