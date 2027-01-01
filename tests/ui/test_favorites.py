import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.core.places import PlacesStore
from day41.ui.main_window import MainWindow


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "work").mkdir()
    (tmp_path / "other").mkdir()
    with zipfile.ZipFile(tmp_path / "work" / "a.zip", "w") as made:
        made.writestr("inner.txt", "x")
    return tmp_path


def opened(qtbot, window: MainWindow, act) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        act()


def start(qtbot, folder: Path) -> MainWindow:  # type: ignore[no-untyped-def]
    window = MainWindow(LibarchiveBackend())
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    opened(qtbot, window, lambda: window.open_path(folder / "work"))
    return window


def texts(actions) -> list[str]:  # type: ignore[no-untyped-def]
    return [action.text() for action in actions]


def press(qtbot, window: MainWindow, key: Qt.Key) -> None:  # type: ignore[no-untyped-def]
    window.view.setFocus()
    opened(
        qtbot,
        window,
        lambda: qtbot.keyClick(window.view, key, Qt.KeyboardModifier.ControlModifier),
    )


def test_add_and_open_by_shortcut(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    qtbot.keyClick(window.view, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert texts(window.favorites.favorite_actions) == ["work"]
    opened(qtbot, window, lambda: window.open_path(folder / "other"))
    window.favorites.add_action.trigger()
    press(qtbot, window, Qt.Key.Key_1)
    assert window.cwd == str(folder / "work")
    assert PlacesStore().load().favorites[1]["path"] == str(folder / "other")


def test_the_tenth_favorite_is_ctrl_0(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    PlacesStore().set_favorites(
        [{"name": f"f{n}", "path": str(folder / "work")} for n in range(9)]
        + [{"name": "tenth", "path": str(folder / "other")}, {"name": "n", "path": "/"}]
    )
    window = start(qtbot, folder)
    actions = window.favorites.favorite_actions
    assert [a.shortcut().toString() for a in actions[8:]] == ["Ctrl+9", "Ctrl+0", ""]
    press(qtbot, window, Qt.Key.Key_0)
    assert window.cwd == str(folder / "other")


def test_organise_renames_moves_and_removes(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    PlacesStore().set_favorites([{"name": n, "path": f"/{n}"} for n in ("a", "b\u202e", "c")])
    window = start(qtbot, folder)
    window.favorites.organise_action.trigger()
    dialog = window.favorites.dialog
    assert dialog is not None
    dialog.list.item(0).setText("renamed")
    dialog.list.setCurrentRow(2)
    dialog.up_button.click()
    dialog.list.setCurrentRow(0)
    dialog.down_button.click()
    dialog.list.setCurrentRow(0)
    dialog.remove_button.click()
    dialog.accept()
    assert PlacesStore().load().favorites == [
        {"name": "renamed", "path": "/a"},
        {"name": "b\u202e", "path": "/b\u202e"},  # shown escaped, stored as it was
    ]
    assert texts(window.favorites.favorite_actions) == ["renamed", "b\\u202e"]

    window.favorites.organise_action.trigger()
    dialog = window.favorites.dialog
    assert dialog is not None
    dialog.remove_button.click()
    dialog.reject()
    assert len(PlacesStore().load().favorites) == 2


def test_a_missing_favorite_says_so(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    PlacesStore().set_favorites([{"name": "gone", "path": str(folder / "gone")}])
    window = start(qtbot, folder)
    press(qtbot, window, Qt.Key.Key_1)
    assert "gone" in window.notice_label.text() and window.cwd == str(folder / "work")


def test_history_and_clear(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    favorites = window.favorites
    assert not favorites.clear_action.isVisible()
    archive = folder / "work" / "a.zip"
    for _ in range(2):  # reading it again does not list it twice
        opened(qtbot, window, lambda: window.open_path(archive, history="none"))
    assert PlacesStore().load().history == [str(archive)]
    assert len(favorites.history_actions) == 1 and favorites.clear_action.isVisible()
    file_menu = window.menuBar().actions()[0].menu()
    entries = file_menu.actions()  # type: ignore[union-attr]
    assert entries.index(favorites.history_actions[0]) < entries.index(favorites.clear_action)
    assert entries[-1].shortcut().toString() == "Ctrl+W"
    favorites.add_action.trigger()  # in an archive, the archive is the favorite
    assert PlacesStore().load().favorites == [{"name": "a.zip", "path": str(archive)}]
    opened(qtbot, window, lambda: window.open_path(folder / "other"))
    opened(qtbot, window, favorites.history_actions[0].trigger)
    assert window.archive == str(archive)
    favorites.clear_action.trigger()
    assert favorites.history_actions == [] and PlacesStore().load().history == []
    assert not favorites.clear_action.isVisible()


def test_hostile_names_are_shown_escaped(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    PlacesStore().remember("/x/a&b\u202e\n\t.zip")
    PlacesStore().remember("/" + "long/" * 30 + "end.zip")
    window = start(qtbot, folder)
    long, hostile = texts(window.favorites.history_actions)
    assert hostile == "/x/a&&b\\u202e\\u000a\\u0009.zip"
    assert len(long) == 60 and "…" in long and long.endswith("end.zip")
