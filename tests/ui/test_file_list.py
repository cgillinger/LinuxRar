"""Column choice, flat view, the comment pane and the key to the filter field."""

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication
from test_commands import Fake

from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.settings import SettingsStore
from day41.ui.entry_model import CHECKSUM, MODIFIED, NAME, PACKED, SIZE, TYPE
from day41.ui.main_window import MainWindow


class Archive(Fake):
    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        entries = [
            ArchiveEntry("empty", is_dir=True),
            ArchiveEntry("top.txt", size=1),
            ArchiveEntry("sub/top.txt", size=2),
            ArchiveEntry("sub/deep/low.txt", size=3),
        ]
        return ArchiveListing(archive, "RAR", entries, comment="hello")


FLAT = {"..", "top.txt", "sub/top.txt", "sub/deep/low.txt"}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "x.rar").write_bytes(b"x")
    (tmp_path / "new.txt").write_bytes(b"x")
    return tmp_path


def start(qtbot, path: Path) -> MainWindow:  # type: ignore[no-untyped-def]
    window = MainWindow(Archive())
    qtbot.addWidget(window)
    window.show()
    opened(qtbot, window, path)
    return window


def opened(qtbot, window: MainWindow, path: Path, **more: str) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(path, **more)


def names(window: MainWindow) -> set[str]:
    return {str(window.model.index(r, NAME).data()) for r in range(window.model.rowCount())}


def hidden(window: MainWindow) -> list[int]:
    return [c for c in range(6) if window.view.isColumnHidden(c)]


def entry(window: MainWindow, column: int):  # type: ignore[no-untyped-def]
    window.columns.menu = window.columns.build_menu()
    return window.columns.menu.actions()[column]


def test_columns_are_chosen_and_remembered(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    assert hidden(window) == [PACKED, CHECKSUM]
    window.view.horizontalHeader().customContextMenuRequested.emit(QPoint(5, 5))
    assert window.columns.menu is not None and window.columns.menu.isVisible()
    window.columns.menu.close()
    assert not entry(window, NAME).isEnabled()
    assert not entry(window, PACKED).isEnabled()  # not a disk column
    entry(window, TYPE).trigger()
    assert hidden(window) == [PACKED, TYPE, CHECKSUM]
    assert SettingsStore().load()["columns"] == ["type"]
    opened(qtbot, window, folder / "x.rar")
    assert hidden(window) == [TYPE]
    entry(window, PACKED).trigger()
    assert hidden(window) == [PACKED, TYPE]
    again = start(qtbot, folder / "x.rar")
    assert hidden(again) == [PACKED, TYPE]
    entry(again, PACKED).trigger()
    assert hidden(again) == [TYPE]
    opened(qtbot, again, folder)
    assert hidden(again) == [PACKED, TYPE, CHECKSUM]  # "shown", but this is a disk
    window.wait_for_jobs(5)
    again.wait_for_jobs(5)


def test_reset_restores_columns_and_widths(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"columns": ["size", "modified"], "exact_sizes": True})
    window = start(qtbot, folder / "x.rar")
    assert hidden(window) == [SIZE, MODIFIED]
    header = window.view.horizontalHeader()
    header.resizeSection(NAME, 100)
    window.columns.build_menu().actions()[-1].trigger()
    assert hidden(window) == [] and SettingsStore().load()["columns"] == []
    assert [header.sectionSize(c) for c in (NAME, SIZE, PACKED, TYPE)] == [340, 130, 130, 180]
    window.wait_for_jobs(5)


def test_unknown_columns_in_the_file_are_ignored(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().path.parent.mkdir(parents=True, exist_ok=True)
    SettingsStore().path.write_text('{"columns": ["name"], "flat_view": 1}')
    values = SettingsStore().load()
    assert values["columns"] == [] and values["flat_view"] is False


def test_flat_view_lists_every_file_with_its_path(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    assert not window.flat_action.isEnabled()
    opened(qtbot, window, folder / "x.rar")
    window.navigate(window.tree.find("sub"))  # type: ignore[arg-type]
    window.flat_action.trigger()
    assert names(window) == FLAT and SettingsStore().load()["flat_view"] is True
    # Add and Paste go to the archive's root, and there is no folder history.
    assert window.folder is window.tree.root and window.flows._base() == ""
    assert not window.back_action.isEnabled()
    assert window.address.text() == str(folder / "x.rar")
    window.flat_action.trigger()
    assert names(window) == {"..", "empty", "sub", "top.txt"}
    window.flat_action.trigger()
    window.go_up()  # ".." leaves the archive
    qtbot.waitUntil(lambda: not window.in_archive, timeout=5000)
    assert not window.flat_action.isEnabled() and "x.rar" in names(window)
    window.wait_for_jobs(5)


def test_add_from_flat_view_lands_in_the_root(qtbot, folder, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    into: list[str] = []
    monkeypatch.setattr(window.flows, "paste_into_archive", lambda _, to: into.append(to))
    opened(qtbot, window, folder / "x.rar", inner="sub")
    window._add_dropped([folder / "new.txt"])
    window.flat_action.trigger()
    window._add_dropped([folder / "new.txt"])  # as Paste does, into the current folder
    assert into == ["sub", ""] and window.flows._base() == ""
    opened(qtbot, window, folder / "x.rar", inner="sub")  # asked for a folder
    window._add_dropped([folder / "new.txt"])
    assert into[-1] == ""
    window.wait_for_jobs(5)


def test_rename_checks_the_folder_the_file_is_in(qtbot, folder, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"flat_view": True})
    window = start(qtbot, folder / "x.rar")
    edits: list[str] = []
    told: list[str] = []
    monkeypatch.setattr(window.editing, "_edit", lambda kind, *_: edits.append(kind))
    monkeypatch.setattr(window, "_tell", lambda _, text, *a: told.append(text))

    def rename(path: str, new: str) -> None:
        # A modifier left over from an earlier test's key click would extend the selection.
        window.view.clearSelection()
        window.view.selectRow(window.model.row_of(path))
        window.editing.rename()
        dialog = window.editing.name_dialog
        assert dialog is not None
        dialog.edit.setText(new)
        dialog.accept()

    rename("sub/deep/low.txt", "top.txt")  # taken in the root and in sub, not here
    assert edits == ["rename"] and told == []
    rename("sub/top.txt", "deep")  # a real neighbour
    assert edits == ["rename"] and told == ["That name is already taken."]
    window.wait_for_jobs(5)


def test_flat_view_keeps_through_filter_and_relists(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"flat_view": True})
    window = start(qtbot, folder / "x.rar")
    assert names(window) == FLAT
    window.search.setText("sub")  # folders are not rows here either
    window.run_search()
    assert names(window) == set()
    window.search.setText("low")
    window.run_search()
    assert names(window) == {"sub/deep/low.txt"}
    window.flat_action.trigger()  # the filter stays over the toggle
    assert window.search.text() == "low" and names(window) == {"sub/deep/low.txt"}
    window.flat_action.trigger()
    window.search.setText("")
    window.run_search()
    assert names(window) == FLAT
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.read_names_as("CP437")
    assert names(window) == FLAT
    window.wait_for_jobs(5)  # _relist does nothing while a listing thread lives
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window._relist()  # after a job
    assert names(window) == FLAT
    # A file asked for by folder and name is found by its path, not the first of that name.
    opened(qtbot, window, folder / "x.rar", inner="sub", select="top.txt")
    assert [n.path for n in window._selected()] == ["sub/top.txt"]
    window.wait_for_jobs(5)


@pytest.mark.parametrize("before", [False, True])
def test_toggled_while_a_listing_is_on_its_way(qtbot, folder, before) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"flat_view": before})
    window = start(qtbot, folder / "x.rar")
    window.wait_for_jobs(5)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window._relist()
        window.flat_action.trigger()
    assert (names(window) == FLAT) is not before
    window.wait_for_jobs(5)


def test_comment_pane_can_be_hidden(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder / "x.rar")
    assert window.comment_pane.isVisible()
    window.comment_pane_action.trigger()
    assert not window.comment_pane.isVisible()
    assert SettingsStore().load()["comment_pane"] is False
    again = start(qtbot, folder / "x.rar")
    assert not again.comment_pane.isVisible()
    again.comment_pane_action.trigger()
    assert again.comment_pane.isVisible()
    window.wait_for_jobs(5)
    again.wait_for_jobs(5)


def test_file_list_menu(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    options = next(a.menu() for a in window.menuBar().actions() if a.text() == "Optio&ns")
    entries = options.actions()  # type: ignore[union-attr]
    at = entries.index(window.encoding_menu.menuAction())
    separator = entries[at - 1].menu().actions()[2]  # type: ignore[union-attr]
    assert separator.isSeparator()
    assert entries[at - 1].menu().actions() == [  # type: ignore[union-attr]
        window.details_action,
        window.list_action,
        separator,
        window.flat_action,
        window.comment_pane_action,
    ]
    window.wait_for_jobs(5)


def test_ctrl_e_goes_to_the_filter_field(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder / "x.rar")
    window.activateWindow()
    window.search.setText("low")
    window.view.setFocus()
    try:
        qtbot.keyClick(window.view, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
        assert QApplication.focusWidget() is window.search
        assert window.search.selectedText() == "low"
    finally:
        # QTest keeps Ctrl "held" after a shortcut, which would change how later tests select.
        qtbot.keyClick(window.search, Qt.Key.Key_Shift)
    window.wait_for_jobs(5)
