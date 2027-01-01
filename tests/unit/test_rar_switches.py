from pathlib import Path

import pytest

from day41.backends.rar.create import _switches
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
