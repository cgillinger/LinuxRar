"""Options → Name encoding (ADR 0013)."""

import zipfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from day41.backends.base import Capability
from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.router import Backends
from day41.ui.main_window import MainWindow

NAME = "привет.txt"


class NoRar:
    capabilities = Capability.NONE
    creatable = ()

    def can_open(self, archive: Path) -> bool:
        return False

    def outdated_engine(self) -> None:
        return None


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    raw = NAME.encode("cp866")
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as made:
        made.writestr("#" * len(raw), b"hello")
    archive.write_bytes(archive.read_bytes().replace(b"#" * len(raw), raw))
    win = MainWindow(Backends(NoRar(), LibarchiveBackend()), temp_root=tmp_path / "temp")
    win.archive_path = archive
    qtbot.addWidget(win)
    with qtbot.waitSignal(win.listing_finished, timeout=5000):
        win.open_path(archive)
    return win


def choose(qtbot, window: MainWindow, code: str) -> None:  # type: ignore[no-untyped-def]
    action = next(a for a in window.encoding_group.actions() if a.data() == code)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        action.trigger()


def names(window: MainWindow) -> list[str]:
    assert window.listing is not None
    return [entry.path for entry in window.listing.entries]


def checked(window: MainWindow) -> str:
    return window.encoding_group.checkedAction().data()


def test_choosing_a_code_page_lists_the_archive_again(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    assert "Name encoding" in window.notice_label.text()
    assert names(window) != [NAME] and checked(window) == ""
    assert window.encoding_label.isHidden()
    assert window.can() & Capability.EDIT

    choose(qtbot, window, "CP866")
    assert names(window) == [NAME] and checked(window) == "CP866"
    assert window.encoding_label.text() == "Names read as CP866"
    assert not window.encoding_label.isHidden()
    assert not window.can() & Capability.EDIT

    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.archive)  # as after a job: the choice stays
    assert names(window) == [NAME]

    choose(qtbot, window, "SHIFT_JIS")  # the names do not fit: nothing changes
    assert "cannot be read as SHIFT_JIS" in window.notice_label.text()
    assert names(window) == [NAME] and checked(window) == "CP866"

    choose(qtbot, window, "")
    assert names(window) != [NAME] and window.encoding_label.isHidden()


def test_another_archive_starts_as_stored(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    choose(qtbot, window, "CP866")
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.archive_path.parent)
    assert not window.encoding_menu.isEnabled() and checked(window) == ""
    assert window.encoding_label.isHidden()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.archive_path)
    assert names(window) != [NAME]


def test_copy_extracts_under_the_read_name(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    QApplication.clipboard().clear()
    choose(qtbot, window, "CP866")
    window.view.selectAll()
    window.copy_files_action.trigger()

    def urls() -> list[Path]:
        data = QApplication.clipboard().mimeData()
        return [] if data is None else [Path(url.toLocalFile()) for url in data.urls()]

    qtbot.waitUntil(lambda: bool(urls()))
    copied = urls()
    assert [(p.name, p.read_bytes()) for p in copied] == [(NAME, b"hello")]
    window.close()


def test_extract_here_uses_the_code_page(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    choose(qtbot, window, "CP866")
    window.flows.extract_now(here=True)
    made = window.archive_path.parent / NAME
    qtbot.waitUntil(lambda: made.exists() and not window.jobs.busy)
    assert made.read_bytes() == b"hello"
