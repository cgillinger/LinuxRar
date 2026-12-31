"""The settings file."""

import json
from pathlib import Path

import pytest

from day41.core import jsonfile
from day41.core.settings import DEFAULTS, SettingsStore


def test_missing_file_and_two_stores(tmp_path: Path) -> None:
    path = tmp_path / "day41" / "settings.json"
    first, second = SettingsStore(path), SettingsStore(path)
    assert first.load() == DEFAULTS and not path.exists()
    first.save({"show_hidden": True})
    second.save({"level": 5})
    assert first.load() == DEFAULTS | {"show_hidden": True, "level": 5}
    assert not list(path.parent.glob("*.bad-*"))


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[1]",
        "[" * 100_000,
        " " * (jsonfile.LIMIT + 1),
        json.dumps({"level": 9, "show_hidden": 1, "add_folder": "relative", "password": "x"}),
    ],
)
def test_a_file_not_understood_is_kept(tmp_path: Path, content: str) -> None:
    path = tmp_path / "settings.json"
    path.write_text(content)
    store = SettingsStore(path)
    assert store.load() == DEFAULTS
    store.save({"viewer": "hex"})
    assert (tmp_path / "settings.json.bad-1").read_text() == content
    assert json.loads(path.read_text()) == {"viewer": "hex"}


def test_unsound_values_are_not_written(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "s.json")
    store.save({"format": "NOPE", "level": True, "extract_folder": "/a\0b", "secret": "x"})
    assert json.loads(store.path.read_text()) == {}
