"""Options → File list → List: names only, in columns."""

from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtWidgets import QApplication
from test_commands import Fake

from day41.core.disk import DiskEntry
from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.settings import SettingsStore
from day41.ui.entry_model import NAME, SIZE
from day41.ui.main_window import MainWindow

LONG = "a-very-much-longer-file-name-than-the-others.txt"
PAD = Qt.KeyboardModifier.KeypadModifier
CTRL = Qt.KeyboardModifier.ControlModifier


class Archive(Fake):
    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        entries = [
            ArchiveEntry("sub", is_dir=True),
            ArchiveEntry("sub/inside", size=1),
            ArchiveEntry("a.txt", size=1),
            ArchiveEntry("b.jpg", size=2),
            ArchiveEntry(LONG, size=3),
        ]
        return ArchiveListing(archive, "RAR", entries)


def opened(qtbot, tmp_path: Path) -> MainWindow:  # type: ignore[no-untyped-def]
    (tmp_path / "x.rar").write_bytes(b"x")
    window = MainWindow(Archive(), temp_root=tmp_path / "temp")
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(tmp_path / "x.rar")
    return window


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    made = opened(qtbot, tmp_path)
    made.list_action.trigger()
    made.focus_list()
    yield made
    made.wait_for_jobs(5)


def row(window: MainWindow, name: str) -> int:
    return window.model.row_of(name)


def current(window: MainWindow) -> tuple[int, int]:
    index = window.list_view.currentIndex()
    return index.row(), index.column()


def selected(window: MainWindow) -> set[str]:
    return {n.name for n in window._selected()}


def go_to(window: MainWindow, name: str) -> None:
    window._select(name)
    assert selected(window) == {name}


def click(qtbot, window: MainWindow, name: str, modifier=Qt.KeyboardModifier.NoModifier) -> None:  # type: ignore[no-untyped-def]
    place = window.list_view.visualRect(window.model.index(row(window, name), NAME)).center()
    qtbot.mouseClick(window.list_view.viewport(), Qt.MouseButton.LeftButton, modifier, place)


def test_the_menu_switches_and_saves(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    assert window.list_view.isVisible() and not window.view.isVisible()
    assert window.list_view.hasFocus()
    assert SettingsStore().load()["list_view"] is True
    window.details_action.trigger()
    assert window.view.isVisible() and not window.list_view.isVisible()
    assert window.view.hasFocus() and not window.list_action.isChecked()
    assert SettingsStore().load()["list_view"] is False


def test_the_saved_choice_is_restored(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"list_view": True})
    window = opened(qtbot, tmp_path)
    assert window.list_action.isChecked() and window.list_view.isVisible()
    assert window.list_view.hasFocus() and not window.view.isVisible()


def test_selection_and_cursor_survive_the_switch(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    click(qtbot, window, "a.txt")
    click(qtbot, window, LONG, CTRL)
    assert selected(window) == {"a.txt", LONG}
    window.details_action.trigger()
    rows = window.view.selectionModel()
    assert rows.isRowSelected(row(window, "a.txt")) and rows.isRowSelected(row(window, LONG))
    rows.setCurrentIndex(
        window.model.index(row(window, "b.jpg"), SIZE), QItemSelectionModel.SelectionFlag.NoUpdate
    )
    window.list_action.trigger()
    assert current(window) == (row(window, "b.jpg"), NAME)
    assert selected(window) == {"a.txt", LONG}


def test_long_names_are_not_cut_to_the_first_rows_width(window) -> None:  # type: ignore[no-untyped-def]
    window.list_view.doItemsLayout()
    index = window.model.index(row(window, LONG), NAME)
    needed = window.list_view.fontMetrics().horizontalAdvance(LONG)
    assert window.list_view.visualRect(index).width() > needed


def test_one_very_long_name_does_not_widen_every_column(window) -> None:  # type: ignore[no-untyped-def]
    names = [DiskEntry(n, f"/{n}", False, 1, 0) for n in ("a", "b", "z" * 200)]
    window.model.set_nodes(names)
    window.list_view.doItemsLayout()
    for at in range(3):
        assert window.list_view.visualRect(window.model.index(at, NAME)).width() <= 400


def test_the_current_item_stays_in_sight(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.model.set_nodes([DiskEntry(f"{n:03}", f"/{n}", False, 1, 0) for n in range(300)])
    last = window.model.index(299, NAME)
    window.view.selectionModel().setCurrentIndex(last, QItemSelectionModel.SelectionFlag.NoUpdate)
    for action, view in (
        (window.details_action, window.view),
        (window.list_action, window.list_view),
    ):
        action.trigger()
        QApplication.processEvents()
        assert view.viewport().rect().intersects(view.visualRect(last))


def test_enter_opens_a_folder_and_dot_dot_goes_up(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    go_to(window, "sub")
    qtbot.keyClick(window.list_view, Qt.Key.Key_Return)
    assert window.folder.path == "sub"
    window.list_view.setCurrentIndex(window.model.index(0, NAME))
    qtbot.keyClick(window.list_view, Qt.Key.Key_Return)
    assert window.folder.path == ""
    assert current(window) == (row(window, "sub"), NAME) and selected(window) == {"sub"}
    qtbot.keyClick(window.list_view, Qt.Key.Key_Return)
    qtbot.keyClick(window.list_view, Qt.Key.Key_Backspace)
    assert window.folder.path == ""


def test_marking_type_ahead_and_select_all(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.view.selectionModel().clearSelection()
    qtbot.keyClick(window.list_view, "b")
    assert current(window) == (row(window, "b.jpg"), NAME)
    go_to(window, "a.txt")
    window.view.selectionModel().clearSelection()
    qtbot.keyClick(window.list_view, Qt.Key.Key_Insert)
    assert selected(window) == {"a.txt"}
    assert current(window)[0] == row(window, "a.txt") + 1
    qtbot.keyClick(window.list_view, Qt.Key.Key_A, CTRL)
    assert selected(window) == {"sub", "a.txt", "b.jpg", LONG}
    assert not window.view.selectionModel().isRowSelected(0)


def test_mask_selection_shows_in_both(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.view.selectionModel().clearSelection()
    qtbot.keyClick(window.list_view, Qt.Key.Key_Plus, PAD)
    dialog = window.selector.dialog
    assert dialog is not None
    dialog.mask_edit.setText("*.txt")
    dialog.accept()
    assert selected(window) == {"a.txt", LONG}
    assert window.list_view.hasFocus()
    window.details_action.trigger()
    assert window.view.selectionModel().isRowSelected(row(window, "a.txt"))


def test_del_and_f2_reach_the_same_actions(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    assert set(window.view.actions()) <= set(window.list_view.actions())
    fired: list[str] = []
    for action, name in ((window.delete_action, "delete"), (window.rename_action, "rename")):
        action.triggered.disconnect()
        action.triggered.connect(lambda _=False, n=name: fired.append(n))
        action.setEnabled(True)
    go_to(window, "a.txt")
    for action in (window.delete_action, window.rename_action):
        action.setEnabled(True)  # this backend cannot edit
        action.setVisible(True)
    assert QApplication.focusWidget() is window.list_view
    qtbot.keyClick(window.list_view, Qt.Key.Key_Delete)
    qtbot.keyClick(window.list_view, Qt.Key.Key_F2)
    assert fired == ["delete", "rename"]


def test_context_menu_and_drag_out(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    window.list_view.customContextMenuRequested.emit(QPoint(1, 1))
    assert window.context_menu is not None
    assert set(window.commands) <= set(window.context_menu.actions())
    window.context_menu.close()
    dragged: list[bool] = []
    monkeypatch.setattr(window.clipboard, "drag_from_archive", lambda: dragged.append(True))
    window.list_view.drag_requested.disconnect()
    window.list_view.drag_requested.connect(window._drag_out)
    window.list_view.startDrag(Qt.DropAction.CopyAction)
    assert dragged == [True]
