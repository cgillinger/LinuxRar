"""Select, deselect and invert by mask."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from test_commands import Fake

from day41.core.models import ArchiveEntry, ArchiveListing
from day41.ui.entry_model import NAME
from day41.ui.main_window import MainWindow

PAD = Qt.KeyboardModifier.KeypadModifier


class Archive(Fake):
    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        entries = [
            ArchiveEntry("sub", is_dir=True),
            ArchiveEntry("a.TXT", size=1, encrypted=True),
            ArchiveEntry("b.jpg", size=2),
            ArchiveEntry("[1].txt", size=3),
            ArchiveEntry("README", size=4),
        ]
        return ArchiveListing(archive, "RAR", entries)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "sub").mkdir()
    for name in ("a.TXT", "b.jpg", "[1].txt", "README"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "x.rar").write_bytes(b"x")
    return tmp_path


@pytest.fixture(params=["disk", "archive"])
def window(request, qtbot, folder):  # type: ignore[no-untyped-def]
    made = MainWindow(Archive())
    qtbot.addWidget(made)
    made.show()
    with qtbot.waitSignal(made.listing_finished, timeout=5000):
        made.open_path(folder if request.param == "disk" else folder / "x.rar")
    yield made
    made.wait_for_jobs(5)


def selected(window: MainWindow) -> set[str]:
    return {n.name for n in window._selected()} - {"x.rar"}


def answer(window: MainWindow, mask: str | None) -> None:
    dialog = window.selector.dialog
    assert dialog is not None and dialog.mask_edit.text() == "*.*"
    assert dialog.mask_edit.selectedText() == "*.*"
    if mask is None:
        dialog.reject()
    else:
        dialog.mask_edit.setText(mask)
        dialog.accept()
    assert window.selector.dialog is None


ALL = {"sub", "a.TXT", "b.jpg", "[1].txt", "README"}


def test_numpad_selects_deselects_and_inverts(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.view.selectionModel().clearSelection()
    qtbot.keyClick(window.view, Qt.Key.Key_Plus, PAD)
    answer(window, "*.txt")  # also an encrypted file, whose row ends in "*"
    assert selected(window) == {"a.TXT", "[1].txt"}
    qtbot.keyClick(window.view, Qt.Key.Key_Plus, PAD)
    answer(window, "*.JPG")  # added to what was selected
    assert selected(window) == {"a.TXT", "[1].txt", "b.jpg"}
    qtbot.keyClick(window.view, Qt.Key.Key_Minus, PAD)
    answer(window, "[1]*")  # "[" is just a character
    assert selected(window) == {"a.TXT", "b.jpg"}
    qtbot.keyClick(window.view, Qt.Key.Key_Asterisk, PAD)
    assert selected(window) - {"x.rar"} == ALL - {"a.TXT", "b.jpg"}
    assert not window.view.selectionModel().isRowSelected(0)  # ".."


def test_the_default_mask_is_everything(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.selector.select_group()
    assert window.selector.dialog is not None
    window.selector.dialog.accept()
    assert selected(window) == ALL  # names without a dot too
    assert not window.view.selectionModel().isRowSelected(0)
    window.selector.deselect_group()
    answer(window, None)
    assert selected(window) == ALL


def test_menu_entries(window) -> None:  # type: ignore[no-untyped-def]
    commands = window.menuBar().actions()[1].menu()
    texts = [a.text() for a in commands.actions()]  # type: ignore[union-attr]
    assert texts[-3:] == ["Select &group…", "&Deselect group…", "&Invert selection"]
    window.view.selectionModel().clearSelection()
    window.selection_actions[2].trigger()
    assert selected(window) == ALL


def test_the_main_keyboard_still_types_ahead(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    for key, text in ((Qt.Key.Key_Plus, "+"), (Qt.Key.Key_Minus, "-")):
        qtbot.keyClick(window.view, key)
        assert window.selector.dialog is None, text


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Insert])
def test_mark_and_move_down(qtbot, window, key) -> None:  # type: ignore[no-untyped-def]
    window.view.selectionModel().clearSelection()
    row = window.view.currentIndex().row()
    first = window.model.index(row, NAME).data()
    qtbot.keyClick(window.view, key)
    assert [window.model.node(row).name] == [n.name for n in window._selected()], first
    assert window.view.currentIndex().row() == row + 1
