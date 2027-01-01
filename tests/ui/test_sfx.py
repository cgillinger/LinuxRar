from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox
from test_commands import Fake, License, done, load, select

from day41.backends.base import Capability
from day41.backends.rar.sfx import SfxReport
from day41.license.api import LicenseState
from day41.ui.main_window import MainWindow

CONVERT = "Convert archive to S&FX…"
REMOVE = "Remove S&FX module…"


class Sfx(Fake):
    capabilities = Fake.capabilities | Capability.SFX
    module: Path | None = Path("/lib/default.sfx")

    def sfx_state(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix == ".sfx" if archive.suffix in (".rar", ".sfx") else None

    def sfx_module(self):  # type: ignore[no-untyped-def]
        return self.module

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix in (".rar", ".sfx")

    def convert_sfx(self, archive, executable, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("convert", (archive.name, executable)))
        return SfxReport(files_done=1, output=archive.with_suffix(".sfx"))

    def remove_sfx(self, archive, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("remove", archive.name))
        return SfxReport(files_done=1, output=archive.with_suffix(".rar"))


class Installer:
    folder = Path("/nowhere")

    def supported(self) -> bool:
        return True

    def missing(self) -> bool:
        return False


@pytest.fixture
def backend() -> Sfx:
    return Sfx()


@pytest.fixture
def window(qtbot, backend, tmp_path):  # type: ignore[no-untyped-def]
    for name in ("a.rar", "p.sfx", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    win = MainWindow(backend, license_service=License(LicenseState(False, day=1)))
    qtbot.addWidget(win)
    win.show()
    load(qtbot, win, tmp_path)
    yield win
    win.jobs.cancel()
    win.wait_for_jobs(5)


def choose(qtbot, win, name: str, text: str) -> None:  # type: ignore[no-untyped-def]
    select(win, name)
    qtbot.waitUntil(lambda: win.sfx_action.isEnabled() and win.sfx_action.text() == text)


def test_action_follows_the_selection(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert window.sfx_action.shortcut().toString() == "Alt+X"
    assert not window.sfx_action.isEnabled()
    choose(qtbot, window, "a.rar", CONVERT)
    choose(qtbot, window, "p.sfx", REMOVE)
    select(window, "notes.txt")
    qtbot.wait(100)
    assert not window.sfx_action.isEnabled() and window.sfx_action.text() == CONVERT
    load(qtbot, window, tmp_path / "p.sfx")  # the open archive decides
    qtbot.waitUntil(lambda: window.sfx_action.text() == REMOVE)


@pytest.mark.parametrize("executable", [False, True])
def test_convert(qtbot, window, backend, executable) -> None:  # type: ignore[no-untyped-def]
    choose(qtbot, window, "a.rar", CONVERT)
    window.sfx_action.trigger()
    dialog = next(d for d in window.findChildren(QDialog) if hasattr(d, "executable"))
    assert not dialog.executable.isChecked()
    dialog.executable.setChecked(executable)
    dialog.accept()
    done(qtbot, window)
    assert backend.calls == [("convert", ("a.rar", executable))]
    qtbot.waitUntil(lambda: window.message is not None)
    assert "a.sfx" in window.message.text()


def test_remove(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    choose(qtbot, window, "p.sfx", REMOVE)
    window.sfx_action.trigger()
    box = window.message
    next(b for b in box.buttons() if b.text() == "&Remove").click()
    done(qtbot, window)
    assert backend.calls == [("remove", "p.sfx")]


def test_missing_module_offers_get_rar(qtbot, window, backend, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    backend.module = None
    offered: list[bool] = []
    window.installer = Installer()
    monkeypatch.setattr(window, "offer_engine", lambda: offered.append(True))
    choose(qtbot, window, "a.rar", CONVERT)
    window.sfx_action.trigger()
    box = window.message
    assert isinstance(box, QMessageBox) and "default.sfx" in box.text()
    next(b for b in box.buttons() if b.text() == "&Get RAR…").click()
    assert offered == [True] and not backend.calls


def test_missing_module_without_installer(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.module = None
    choose(qtbot, window, "a.rar", CONVERT)
    window.sfx_action.trigger()
    assert "default.sfx" in window.message.text() and not backend.calls
