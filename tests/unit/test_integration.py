import os
import time
from pathlib import Path

import pytest

from day41.core import integration


def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    program = tmp_path / "bin" / "xdg-mime"
    program.parent.mkdir()
    program.write_text(f"#!/bin/sh\n{body}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")


def test_query_and_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = tmp_path / "said"
    fake(
        tmp_path,
        monkeypatch,
        f'echo "$@" >> "{said}"\n'
        f'[ "$3" = application/zip ] && echo {integration.DESKTOP_FILE}\n'
        '[ "$3" = application/x-tar ] && echo other.desktop\nexit 0',
    )
    found = integration.defaults()
    assert found is not None
    assert [kind for kind, ours in found.items() if ours] == ["application/zip"]
    assert integration.make_default(["application/gzip"]) == []
    assert said.read_text().splitlines()[-1] == (
        f"default {integration.DESKTOP_FILE} application/gzip"
    )


def test_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert integration.defaults() is None
    assert integration.make_default(["application/zip"]) == ["application/zip"]


def test_failing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(tmp_path, monkeypatch, "exit 1")
    assert integration.defaults() is None
    assert integration.make_default(["application/zip"]) == ["application/zip"]


def test_slow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(tmp_path, monkeypatch, "exec sleep 5")
    monkeypatch.setattr(integration, "_TIMEOUT", 0.1)
    began = time.monotonic()
    assert integration.defaults() is None
    assert 0.1 <= time.monotonic() - began < 2


def test_menu_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "share"))
    assert not integration.dolphin_menu_installed()
    assert not integration.nautilus_menu_installed()
    menus = tmp_path / "share" / "kio" / "servicemenus"
    menus.mkdir(parents=True)
    for verb in ("add", "extract"):
        (menus / f"io.github.cgillinger.day41.{verb}.desktop").write_text("")
    extensions = tmp_path / "home" / "nautilus-python" / "extensions"
    extensions.mkdir(parents=True)
    (extensions / "day41_menu.py").write_text("")
    assert integration.dolphin_menu_installed() and integration.nautilus_menu_installed()
