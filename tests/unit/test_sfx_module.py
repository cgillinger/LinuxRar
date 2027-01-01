from pathlib import Path

import pytest

from day41.backends.rar import engine


def test_search_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    local, system = tmp_path / "local" / "default.sfx", tmp_path / "usr" / "default.sfx"
    monkeypatch.setattr(engine, "_SFX_SYSTEM", (local, system))
    places = [tmp_path / "data" / "day41" / "rar" / "default.sfx", home / "default.sfx"]
    places += [local, system]
    assert engine.sfx_module() is None
    for path in reversed(places):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x7fELF module")
        assert engine.sfx_module() == path


def test_windows_module_is_passed_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    system = tmp_path / "system.sfx"
    monkeypatch.setattr(engine, "_SFX_SYSTEM", (system,))
    (tmp_path / "default.sfx").write_bytes(b"MZ windows")
    assert engine.sfx_module() is None
    system.write_bytes(b"\x7fELF")
    assert engine.sfx_module() == system
