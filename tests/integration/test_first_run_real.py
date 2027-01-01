"""The first start with RARLAB's real package and the real installer.

Made to run in a clean container against an installed Day 41. Nothing here
touches the user's files: every test gets a private home and installs for itself.

DAY41_RAR_PACKAGE  a real rarlinux-x64-*.tar.gz; without it the module is skipped
DAY41_KEY          a real rarreg.key; only the test that imports it needs it
"""

import datetime
import io
import os
import stat
import tarfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from day41.backends.rar import engine
from day41.backends.rar.install import DoesNotRun, RarInstaller
from day41.core.models import ArchiveError, ErrorKind
from day41.license.api import EVALUATION_DAYS
from day41.license.service import KEY_LIMIT, RarLicense, key_path
from day41.ui.engine_setup import EngineDialog

PACKAGE = os.environ.get("DAY41_RAR_PACKAGE", "")
pytestmark = pytest.mark.skipif(not PACKAGE, reason="DAY41_RAR_PACKAGE is not set")

MARKER = b"NOT-A-KEY-MARKER-12345"


@pytest.fixture(autouse=True)
def no_engine(private_home, monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """No rar on the system is seen, and the engine folder is inside the private home."""
    nothing = tmp_path / "no-programs"
    nothing.mkdir()
    monkeypatch.delenv("DAY41_RAR", raising=False)
    monkeypatch.setenv("PATH", str(nothing))
    monkeypatch.setattr(engine, "_FALLBACK_DIRS", ())
    monkeypatch.setenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(Path.home() / ".cache"))
    assert not engine.private_folder().exists()


def assert_installed() -> None:
    found = engine.locate()
    assert found.path == engine.private_folder() / "rar"
    assert found.can_write and found.version >= (7, 30)
    assert engine.sfx_module() == engine.private_folder() / "default.sfx"


def install_real() -> None:
    installer = RarInstaller()
    installer.install(installer.read(Path(PACKAGE)))
    assert_installed()


def broken_package(path: Path) -> Path:
    """Looks like RAR for Linux, but its rar does not run."""
    program = b"#!/bin/sh\nexit 1\n"
    with tarfile.open(path, "w:gz") as made:
        for name, data in (("rar", program), ("unrar", program), ("license.txt", b"TERMS")):
            info = tarfile.TarInfo(f"rar/{name}")
            info.size, info.mode = len(data), 0o755
            made.addfile(info, io.BytesIO(data))
    return path


def test_installs_from_downloads(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    whole = Path(PACKAGE).read_bytes()
    saved = tmp_path / "Downloads"
    saved.mkdir()
    installer = RarInstaller()
    assert installer.missing()

    dialog = EngineDialog(installer, folder=saved)
    qtbot.addWidget(dialog)
    dialog.open()
    assert "Open RARLAB's download page" in dialog.text.text()
    assert dialog.install.isHidden() and dialog.license.isHidden()

    target = saved / "rarlinux-x64-730.tar.gz"
    target.write_bytes(whole[: len(whole) // 2])  # still being downloaded
    qtbot.wait(2500)
    assert dialog.install.isHidden() and dialog.license.isHidden()
    assert dialog.error.isHidden()

    target.write_bytes(whole)
    qtbot.waitUntil(dialog.license.isVisible, timeout=15000)
    assert dialog.license.toPlainText().strip() and dialog.install.isVisible()
    assert installer.read(target).known and "does not know" not in dialog.text.text()
    assert installer.missing()  # nothing is installed before the license is accepted

    dialog.install.click()
    qtbot.waitUntil(lambda: dialog.result() == QDialog.DialogCode.Accepted, timeout=15000)
    assert not installer.missing()
    assert_installed()


def test_rejects_package_that_does_not_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    installer = RarInstaller()
    bad = installer.read(broken_package(tmp_path / "bad.tar.gz"))
    with pytest.raises(DoesNotRun):
        installer.install(bad)
    assert not engine.private_folder().exists()
    assert not list(engine.private_folder().parent.iterdir())

    install_real()
    with pytest.raises(DoesNotRun):
        installer.install(bad)
    assert_installed()
    assert [path.name for path in engine.private_folder().parent.iterdir()] == ["rar"]


def test_key_refused_without_content_in_message(tmp_path) -> None:  # type: ignore[no-untyped-def]
    install_real()
    assert not RarLicense().state().registered
    garbage, empty, large = tmp_path / "garbage", tmp_path / "empty", tmp_path / "large"
    garbage.write_bytes(MARKER + b"\n")
    empty.touch()
    large.write_bytes((MARKER * (KEY_LIMIT // len(MARKER) + 2))[: KEY_LIMIT + 1])
    refused = (
        (garbage, ErrorKind.USAGE),
        (empty, ErrorKind.USAGE),
        (large, ErrorKind.USAGE),
        (tmp_path, ErrorKind.OPEN),  # a directory
    )
    for source, kind in refused:
        with pytest.raises(ArchiveError) as caught:
            RarLicense().import_key(source)
        assert caught.value.kind is kind, source.name
        for text in (str(caught.value), caught.value.detail):
            assert MARKER.decode() not in text
        assert not os.path.lexists(key_path()), source.name


@pytest.mark.skipif(not os.environ.get("DAY41_KEY"), reason="DAY41_KEY is not set")
def test_key_accepted() -> None:
    install_real()
    # Only plain values leave this block: a traceback would print the key or its owner.
    try:
        state = RarLicense().import_key(Path(os.environ["DAY41_KEY"]))
        after = RarLicense().state()
        results = (state.registered, bool(state.owner), after.registered)
        failure = ""
    except Exception as error:
        results = (False, False, False)
        kind = error.kind.name if isinstance(error, ArchiveError) else ""
        failure = f"{type(error).__name__} {kind}"
    state = after = None
    if failure:
        pytest.fail(f"the key was not imported: {failure}", pytrace=False)
    assert results == (True, True, True), "registered, has an owner, still registered"
    assert stat.S_IMODE(key_path().stat().st_mode) == 0o600


def test_reminder_after_period() -> None:
    install_real()
    start = Path(os.environ["XDG_STATE_HOME"]) / "day41" / "evaluation-start"
    start.parent.mkdir(parents=True)
    start.write_text(datetime.date(2026, 1, 1).isoformat())
    assert not RarLicense().period_open()
    state = RarLicense().state()
    assert not state.registered and state.day is not None and state.day > EVALUATION_DAYS
