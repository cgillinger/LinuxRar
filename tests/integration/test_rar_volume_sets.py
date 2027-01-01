"""Opening and reading volume sets in the window, with the real engine."""

import random
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import locate
from day41.core.models import ArchiveError
from day41.core.operations import CreateOptions, JobControl
from day41.license.api import LicenseState
from day41.ui.main_window import MainWindow

pytestmark = pytest.mark.engine


class Registered:
    def state(self) -> LicenseState:
        return LicenseState(registered=False, day=1)

    def import_key(self, source: Path) -> LicenseState:
        raise NotImplementedError


@pytest.fixture
def parts(tmp_path: Path) -> tuple[RarBackend, Path]:
    try:
        engine = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not engine.can_write:
        pytest.skip("only unrar found; these tests need rar")
    backend = RarBackend(engine, Registered())
    (tmp_path / "big").write_bytes(random.Random(1).randbytes(450_000))
    folder = tmp_path / "set"
    folder.mkdir()
    job = CreateOptions(folder / "x.rar", [tmp_path / "big"], level=0, volume_bytes=100_000)
    assert backend.create(job, lambda _: None, JobControl()).ok
    return backend, folder


@pytest.fixture
def window(qtbot, parts):  # type: ignore[no-untyped-def]
    win = MainWindow(parts[0])
    qtbot.addWidget(win)
    yield win
    win.wait_for_jobs()


def load(qtbot, win: MainWindow, path: Path) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(win.listing_finished, timeout=10_000):
        win.open_path(path)


def test_middle_volume_opens_the_first(qtbot, window, parts) -> None:  # type: ignore[no-untyped-def]
    folder = parts[1]
    load(qtbot, window, folder / "x.part3.rar")
    assert window.archive == str(folder / "x.part1.rar")
    assert "Opened from x.part1.rar" in window.notice_label.text()


def test_missing_first_volume_is_named(qtbot, window, parts) -> None:  # type: ignore[no-untyped-def]
    folder = parts[1]
    (folder / "x.part1.rar").unlink()
    load(qtbot, window, folder / "x.part3.rar")
    assert window.archive == str(folder / "x.part3.rar")
    assert "x.part1.rar is missing" in window.notice_label.text()


def test_missing_later_volume_is_named(qtbot, window, parts) -> None:  # type: ignore[no-untyped-def]
    folder = parts[1]
    (folder / "x.part3.rar").unlink()
    load(qtbot, window, folder / "x.part1.rar")
    assert "x.part3.rar is missing" in window.notice_label.text()
    assert "could not be understood" not in window.notice_label.text()
    window.test_files()
    qtbot.waitUntil(lambda: window.message is not None, timeout=10_000)
    assert isinstance(window.message, QMessageBox)
    assert "x.part3.rar is missing" in window.message.text()


@pytest.mark.parametrize("lost", ["x.part1.rar", "x.part3.rar"])
def test_extract_names_the_missing_volume(  # type: ignore[no-untyped-def]
    qtbot, window, parts, lost: str
) -> None:
    folder = parts[1]
    (folder / lost).unlink()
    load(qtbot, window, folder / ("x.part2.rar" if lost == "x.part1.rar" else "x.part1.rar"))
    window.extract_now()
    qtbot.waitUntil(lambda: window.message is not None, timeout=10_000)
    assert f"{lost} is missing" in window.message.text()


def test_extract_from_a_selected_later_volume(qtbot, window, parts) -> None:  # type: ignore[no-untyped-def]
    folder = parts[1]
    load(qtbot, window, folder)
    window.flows.extract_now([folder / "x.part3.rar"], here=True)
    qtbot.waitUntil(lambda: (folder / "big").exists() and not window.jobs.busy, timeout=10_000)
    assert (folder / "big").stat().st_size == 450_000


def test_repair_a_set_from_the_window(qtbot, window, parts) -> None:  # type: ignore[no-untyped-def]
    folder = parts[1]
    load(qtbot, window, folder / "x.part1.rar")
    window.repair_archive()
    window.repair_dialog.accept()
    qtbot.waitUntil(lambda: window.result_dialog is not None, timeout=20_000)
    assert window.result_dialog.sentence.text() == "No damage was found in the volume set"
