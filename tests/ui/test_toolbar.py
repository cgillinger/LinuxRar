"""Choosing and ordering the toolbar buttons."""

from PySide6.QtCore import Qt
from test_commands import Fake

from day41.core.settings import TOOLBAR_KEYS, SettingsStore
from day41.ui.main_window import MainWindow

ADR_0003 = ["Add", "Extract To", "Test", "View", "Delete", "Find", "Wizard", "Info", "Repair"]


def start(qtbot) -> MainWindow:  # type: ignore[no-untyped-def]
    window = MainWindow(Fake())
    qtbot.addWidget(window)
    return window


def names(window: MainWindow) -> list[str]:
    return [a.iconText() for a in window.toolbar.actions() if not a.isSeparator()]


def choose(window: MainWindow):  # type: ignore[no-untyped-def]
    window.settings_action.trigger()
    assert window.settings_dialog is not None
    return window.settings_dialog


def pick(found, key: str) -> None:  # type: ignore[no-untyped-def]
    for row in range(found.count()):
        if found.item(row).data(Qt.ItemDataRole.UserRole) == key:
            found.setCurrentRow(row)
            return
    raise AssertionError(key)


def test_every_button_has_an_icon_and_a_short_word(qtbot) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot)
    actions = window.toolbar_layout.actions()
    assert set(actions) >= set(TOOLBAR_KEYS) - {"benchmark"}
    for action in actions.values():
        assert not action.icon().isNull()
        assert len(action.iconText()) <= 12


def test_order_is_saved_and_applied(qtbot) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot)
    dialog = choose(window)
    chooser = dialog.buttons
    chooser.shown.setCurrentRow(2)  # Test
    chooser.up_button.click()
    pick(chooser.shown, "delete")
    chooser.remove_button.click()
    chooser.shown.setCurrentRow(0)
    pick(chooser.available, "lock")
    chooser.add_button.click()
    dialog.toolbar_icons.setCurrentIndex(1)
    dialog.toolbar_text.setCurrentIndex(1)
    dialog.accept()

    expected = ["add", "lock", "test", "extract", "view", "find", "wizard", "info", "repair"]
    assert SettingsStore().load()["toolbar"] == expected
    for shown in (window, start(qtbot)):  # now, and the next time
        assert names(shown)[:4] == ["Add", "Lock", "Test", "Extract To"]
        assert "Delete" not in names(shown)
        assert shown.toolbar.iconSize().width() == 24
        assert shown.toolbar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly


def test_reset_gives_the_order_of_adr_0003(qtbot) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"toolbar": ["repair", "info"]})
    window = start(qtbot)
    assert names(window) == ["Repair", "Info"]
    dialog = choose(window)
    dialog.buttons.reset_button.click()
    dialog.accept()
    assert names(window) == ADR_0003
    assert window.toolbar.actions()[-2] is window.repair_separator


def test_repair_is_hidden_wherever_it_is(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"toolbar": ["add", "repair", "test"]})
    window = start(qtbot)  # this engine cannot repair
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(tmp_path)
    assert window.toolbar.actions()[1:3] == [window.repair_separator, window.repair_action]
    assert not window.repair_action.isVisible()
    assert not window.repair_separator.isVisible()
    window.toolbar_layout.apply()
    assert not window.repair_separator.isVisible()


def test_no_separator_without_repair_and_unsound_lists_are_ignored(qtbot) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"toolbar": ["add"]})
    SettingsStore().save({"toolbar": ["add", "add"]})
    SettingsStore().save({"toolbar": ["format-disk"]})
    window = start(qtbot)
    assert window.toolbar.actions() == [window.add_action]
