"""Export and import of settings, profiles and favorites."""

import json
from pathlib import Path

import pytest

from day41.core import transfer
from day41.core.places import PlacesStore
from day41.core.profiles import ProfileStore
from day41.core.settings import DEFAULTS, SettingsStore


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path / "config" / "day41"


def written(tmp_path: Path, content: object) -> Path:
    path = tmp_path / "in.json"
    path.write_text(json.dumps(content))
    return path


def test_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    SettingsStore().save(
        {"theme": "dark", "toolbar": ["test", "add"], "level": 5, "addresses": ["/home/x/work"]}
    )
    ProfileStore().add("Mine", {"solid": True, "exclude": "*.tmp"}, default=True)
    PlacesStore().add_favorite("Work", "/home/x/work")
    out = tmp_path / "out.json"
    transfer.export_to(out)
    assert json.loads(out.read_text())["day41"]["format"] == 1
    assert "addresses" not in json.loads(out.read_text())["settings"]  # history stays here

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "other"))
    PlacesStore().remember("/home/x/old.rar")
    found = transfer.read(out)
    assert found.dropped == 0
    transfer.apply(found)
    values = SettingsStore().load()
    assert (values["theme"], values["toolbar"], values["level"]) == ("dark", ["test", "add"], 5)
    profiles = ProfileStore()
    assert profiles.default == "Mine"
    assert profiles.get("Mine").settings == {"solid": True, "exclude": "*.tmp"}  # type: ignore[union-attr]
    places = PlacesStore().load()
    assert places.favorites == [{"name": "Work", "path": "/home/x/work"}]
    assert places.history == ["/home/x/old.rar"]  # not part of the file


def test_unknown_keys_and_wrong_types_are_dropped_and_counted(tmp_path: Path) -> None:
    SettingsStore().save({"level": 2})
    found = transfer.read(
        written(
            tmp_path,
            {
                "day41": {"format": 1},
                "settings": {"level": "5", "password": "x", "theme": "dark", "show_hidden": 1},
                "profiles": {"profiles": [{"name": "a", "settings": {"password": "x"}}, 7]},
                "favorites": [{"name": "n", "path": "relative"}, {"name": "n", "path": "/\ud800"}],
                "extra": 1,
            },
        )
    )
    assert found.settings == {"theme": "dark"}
    assert found.dropped == 3 + 2 + 2 + 1
    transfer.apply(found)
    assert SettingsStore().load()["level"] == 2  # kept, not reset
    assert ProfileStore().get("a").settings == {}  # type: ignore[union-attr]


def test_a_password_never_leaves(tmp_path: Path, config: Path) -> None:
    config.mkdir(parents=True)
    secret = {"password": "hunter2", "key": "/home/x/rarreg.key"}
    (config / "settings.json").write_text(json.dumps(secret | {"level": 1}))
    (config / "profiles.json").write_text(
        json.dumps({"profiles": [{"name": "p", "settings": secret, **secret}], **secret})
    )
    (config / "places.json").write_text(
        json.dumps({"favorites": [{"name": "f", "path": "/f", **secret}], **secret})
    )
    out = tmp_path / "out.json"
    transfer.export_to(out)
    text = out.read_text()
    assert "hunter2" not in text
    assert "rarreg" not in text
    assert "password" not in text
    assert set(json.loads(text)["settings"]) == set(DEFAULTS) - transfer.HISTORY_KEYS


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        b"{}",
        b'{"day41": {"format": 2}}',
        b'{"day41": {"format": true}}',
        b"[" * 500_000,
        b'{"day41": {"format": 1}, "settings": ' + b"[" * 500_000,
        b'{"day41": {"format": 1}, "x": "' + b"a" * (10 * 1024 * 1024) + b'"}',
        b'{"day41": {"format": 1}, "x": ' + b"9" * 10_000 + b"}",
    ],
    ids=[
        "empty",
        "text",
        "list",
        "no-header",
        "newer",
        "bool",
        "deep",
        "deep-inside",
        "10MiB",
        "int",
    ],
)
def test_hostile_files_are_refused(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "bad.json"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        transfer.read(path)


def test_a_device_is_not_read(tmp_path: Path) -> None:
    with pytest.raises(OSError, match="not a file"):
        transfer.read(Path("/dev/zero"))


def test_profiles_too_large_to_read_again_are_not_imported(tmp_path: Path) -> None:
    ProfileStore().add("Mine", {"solid": True})
    large = [{"name": f"p{i}", "settings": {"exclude": "x" * 4000}} for i in range(100)]
    content = {"day41": {"format": 1}, "profiles": {"profiles": large}}
    found = transfer.read(written(tmp_path, content))
    assert found.profiles is None
    assert found.dropped == 100
    transfer.apply(found)
    assert ProfileStore().get("Mine") is not None
