"""The Find window."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from test_commands import Fake

from day41.core import find
from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.settings import SettingsStore
from day41.ui.entry_model import NAME
from day41.ui.find import FindDialog, make_row
from day41.ui.main_window import MainWindow


class Archives(Fake):
    def __init__(self) -> None:
        super().__init__()
        self.passwords: list[str | None] = []

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        self.passwords.append(password)
        entries = [ArchiveEntry("sub", is_dir=True), ArchiveEntry("sub/needle.txt", size=3)]
        return ArchiveListing(archive, "RAR", entries)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "a.rar").write_bytes(b"x")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "needle.txt").write_text("hay needle")
    (tmp_path / "docs" / ".needle").write_text("x")
    (tmp_path / "docs" / "new\nline\u202e.needle").write_text("x")
    return tmp_path


@pytest.fixture
def window(qtbot, folder):  # type: ignore[no-untyped-def]
    made = MainWindow(Archives())
    qtbot.addWidget(made)
    made.show()
    with qtbot.waitSignal(made.listing_finished, timeout=5000):
        made.open_path(folder)
    yield made
    made.stop_finding()
    made.wait_for_jobs(5)


def opened(window: MainWindow) -> FindDialog:
    window.find_action.trigger()
    assert window.find_dialog is not None
    return window.find_dialog


def search(qtbot, dialog: FindDialog, names: str) -> None:  # type: ignore[no-untyped-def]
    dialog.names.setText(names)
    qtbot.keyClick(dialog.names, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not dialog.searching, timeout=5000)


def names(dialog: FindDialog) -> list[str]:
    return [dialog.model.index(r, 0).data() for r in range(dialog.model.rowCount())]


def current(window: MainWindow) -> str:
    return str(window.model.index(window.view.currentIndex().row(), NAME).data())


def choose(dialog: FindDialog, name: str) -> None:
    dialog.table.selectRow(names(dialog).index(name))


def test_one_window_that_starts_where_the_main_window_is(window, folder) -> None:  # type: ignore[no-untyped-def]
    dialog = opened(window)
    assert dialog.place.path() == str(folder) and not dialog.isModal()
    assert dialog.subfolders.isChecked() and dialog.archives.isChecked()
    assert not dialog.hidden.isChecked()
    dialog.names.setText("kept")
    assert opened(window) is dialog and dialog.names.text() == "kept"


def test_hits_are_listed_escaped_and_located_on_disk(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    dialog = opened(window)
    dialog.archives.setChecked(False)
    search(qtbot, dialog, "needle")
    assert sorted(names(dialog)) == ["needle.txt", "new\\u000aline\\u202e.needle"]
    assert dialog.status.text() == "2 found"
    choose(dialog, "needle.txt")
    assert dialog.view_button.isEnabled()
    ran = dialog.run
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        qtbot.keyClick(dialog.table, Qt.Key.Key_Return)
    assert dialog.run is ran and dialog.isVisible()
    assert window.cwd == str(folder / "docs") and current(window) == "needle.txt"
    dialog.view_button.click()
    qtbot.waitUntil(lambda: dialog.viewer is not None, timeout=5000)


def test_a_hidden_hit_turns_hidden_files_on(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    dialog = opened(window)
    dialog.hidden.setChecked(True)
    search(qtbot, dialog, ".needle")
    choose(dialog, ".needle")
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        dialog.locate()
    assert window.hidden_action.isChecked() and current(window) == ".needle"
    assert SettingsStore().load()["show_hidden"] is False


def test_a_hit_in_the_open_archive(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(folder / "a.rar")
    window._password = "secret"
    dialog = opened(window)
    assert dialog.place.path() == str(folder / "a.rar")
    search(qtbot, dialog, "needle")
    assert dialog.run is not None and dialog.run.options.password == "secret"
    assert dialog.model.index(0, 1).data() == f"{folder}/a.rar/sub"
    choose(dialog, "needle.txt")
    assert not dialog.view_button.isEnabled()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        dialog.locate()
    assert window.folder.path == "sub" and current(window) == "needle.txt"
    assert window._backend.passwords[-1] == "secret"
    # Another place gets neither the password nor the folder.
    dialog.place.setText(str(folder))
    search(qtbot, dialog, "needle")
    assert dialog.run.options.password is None and not dialog.run.options.inside


@pytest.mark.parametrize(("place", "hexed"), [("/", "5G"), ("relative", ""), ("", "")])
def test_what_cannot_be_searched_is_told(window, place: str, hexed: str) -> None:  # type: ignore[no-untyped-def]
    dialog = opened(window)
    dialog.place.setText(place)
    dialog.hex.setChecked(bool(hexed))
    dialog.text.setText(hexed)
    dialog.start()
    assert dialog.error.text() and dialog.run is None


@pytest.mark.parametrize("how", ["stop", "close", "quit"])
def test_stopping_and_stale_callbacks(qtbot, window, monkeypatch, how: str) -> None:  # type: ignore[no-untyped-def]
    runs = []

    def slow(options, reader, new_folder, on_hit, on_place, cancel):  # type: ignore[no-untyped-def]
        runs.append((on_hit, cancel))
        cancel.wait(5)
        return find.FindSummary(cancelled=cancel.is_set())

    monkeypatch.setattr(find, "find", slow)
    dialog = opened(window)
    dialog.start()
    qtbot.waitUntil(lambda: len(runs) == 1)
    dialog.start()
    qtbot.waitUntil(lambda: len(runs) == 2)
    assert runs[0][1].is_set() and not runs[1][1].is_set()
    runs[0][0](find.Hit("/tmp/stale"))
    {"stop": dialog.stop_button.click, "close": dialog.reject, "quit": window.close}[how]()
    assert runs[1][1].is_set()
    qtbot.waitUntil(lambda: not dialog.searching, timeout=5000)
    assert names(dialog) == [] and dialog.status.text() == "Stopped: 0 found"


def test_what_was_skipped_and_the_limit(window) -> None:  # type: ignore[no-untyped-def]
    dialog = opened(window)
    run_summary = find.FindSummary(limited=True, skipped_count=1)
    run_summary.skipped.append(("/x/\u202ea", find.Skip.PASSWORD))
    dialog.start()
    assert dialog.run is not None
    dialog._done(dialog.run, run_summary)
    assert "first 10000" in dialog.status.text()
    assert dialog.skipped.text() == "1 could not be searched"
    assert dialog.skipped_text() == "/x/\\u202ea: needs a password"


def test_sorting(window) -> None:  # type: ignore[no-untyped-def]
    dialog = opened(window)
    dialog.model.add([make_row(find.Hit("/t/b", size=1)), make_row(find.Hit("/t/a", size=2))])
    assert names(dialog) == ["b", "a"]
    dialog.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    assert names(dialog) == ["a", "b"]
