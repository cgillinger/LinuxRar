import json
from pathlib import Path

import pytest

from day41.core import places
from day41.core.places import PlacesStore


def test_favorites_and_history_are_kept_in_order(tmp_path: Path) -> None:
    store = PlacesStore(tmp_path / "places.json")
    assert store.load().favorites == [] and store.load().history == []
    assert store.add_favorite("one", "/a") and store.add_favorite("two", "/b")
    assert store.add_favorite("again", "/a")  # already there, under its first name
    for number in range(25):
        store.remember(f"/x/{number}.rar")
    store.remember("/x/20.rar")
    found = PlacesStore(store.path).load()
    assert found.favorites == [{"name": "one", "path": "/a"}, {"name": "two", "path": "/b"}]
    assert found.history[:3] == ["/x/20.rar", "/x/24.rar", "/x/23.rar"]
    assert len(found.history) == places.HISTORY_LIMIT == len(set(found.history))
    store.clear_history()
    assert store.load().history == [] and len(store.load().favorites) == 2


def test_a_name_that_is_not_utf8_survives(tmp_path: Path) -> None:
    store = PlacesStore(tmp_path / "places.json")
    store.remember("/tmp/\udcff.rar")
    assert store.load().history == ["/tmp/\udcff.rar"]


@pytest.mark.parametrize(
    "content", [b"{", b"[1]", b"\xff", b"[" * 100_000, b'{"favorites": 3, "history": "x"}']
)
def test_a_damaged_file_is_ignored_and_set_aside(tmp_path: Path, content: bytes) -> None:
    store = PlacesStore(tmp_path / "places.json")
    store.path.write_bytes(content)
    assert store.load().favorites == [] and store.load().history == []
    store.remember("/a.rar")
    assert store.load().history == ["/a.rar"]
    assert (tmp_path / "places.json.bad-1").read_bytes() == content


def test_unsound_entries_are_dropped(tmp_path: Path) -> None:
    store = PlacesStore(tmp_path / "places.json")
    good = {"name": "n", "path": "/p"}
    bad = [1, None, "x", {"name": 1, "path": "/p"}, {"name": "n", "path": "rel"}, {"path": "/q"}]
    paths = [5, None, "relative", "/a\0b", "/\ud800", "/" + "x" * 5000, "/ok", "/ok"]
    store.path.write_text(json.dumps({"favorites": [*bad, good], "history": paths}))
    assert store.load().favorites == [good]
    assert store.load().history == ["/ok"]


def test_nothing_is_written_that_could_not_be_read_back(tmp_path: Path) -> None:
    store = PlacesStore(tmp_path / "places.json")
    store.remember("/a.rar")
    long = [{"name": "é" * 200, "path": f"/{number}{'é' * 4000}"} for number in range(100)]
    with pytest.raises(OSError):
        store.set_favorites(long)
    assert store.load().history == ["/a.rar"]
