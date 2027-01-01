"""Which commands are toolbar buttons, in which order, and how they look."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QObject, QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyle,
    QVBoxLayout,
)

from day41.core.settings import DEFAULTS, TOOLBAR_KEYS, SettingsStore
from day41.ui.entry_model import theme_icon

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

_LARGE, _SMALL = 48, 24
_FALLBACK = QStyle.StandardPixmap.SP_FileDialogStart


class ToolbarLayout(QObject):
    """Fills the window's toolbar as the settings say.

    The buttons are the window's own actions, so one that the window hides (Repair
    where repairing is impossible) is hidden wherever it has been put.
    """

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        # Short words under the icons; the menus keep their full text.
        for key, short in (
            ("comment", window.tr("Comment")),
            ("protect", window.tr("Protect")),
            ("lock", window.tr("Lock")),
            ("sfx", window.tr("SFX")),
            ("convert", window.tr("Convert")),
            ("scan", window.tr("Scan")),
            ("report", window.tr("Report")),
        ):
            self.actions()[key].setIconText(short)
        for action in self.actions().values():
            if action.icon().isNull():
                action.setIcon(theme_icon("application-x-executable", _FALLBACK))

    def actions(self) -> dict[str, QAction]:
        """Every command that can be a button, in the order they are offered."""
        window = self._window
        found: dict[str, QAction | None] = {
            "add": window.add_action,
            "extract": window.extract_action,
            "test": window.test_action,
            "view": window.view_action,
            "delete": window.delete_action,
            "find": window.find_action,
            "wizard": window.wizard_action,
            "info": window.info_action,
            "repair": window.repair_action,
            "comment": window.comment_action,
            "protect": window.protect_action,
            "lock": window.lock_action,
            "sfx": window.sfx_action,
            "convert": window.convert_action,
            "scan": window.scan_action,
            "report": window.report_action,
            "benchmark": getattr(window, "benchmark_action", None),
        }
        return {key: action for key in TOOLBAR_KEYS if (action := found[key]) is not None}

    def apply(self) -> None:
        window = self._window
        values = SettingsStore().load()
        bar, actions = window.toolbar, self.actions()
        size = _SMALL if values["toolbar_icons"] == "small" else _LARGE
        bar.setIconSize(QSize(size, size))
        style = Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        if values["toolbar_text"] == "icons":
            style = Qt.ToolButtonStyle.ToolButtonIconOnly
        bar.setToolButtonStyle(style)
        for action in bar.actions():
            bar.removeAction(action)
        for key in cast("list[str]", values["toolbar"]):
            if key not in actions:
                continue
            if key == "repair" and bar.actions():
                bar.addAction(window.repair_separator)
            bar.addAction(actions[key])
        window.repair_separator.setVisible(window.repair_action.isVisible())


class ToolbarChooser(QHBoxLayout):
    """The available commands to the left, the shown ones, in order, to the right."""

    def __init__(self, actions: dict[str, QAction], shown: list[str]) -> None:
        super().__init__()
        self._actions = actions
        self.available = QListWidget()
        self.shown = QListWidget()
        self.add_button = QPushButton(self.tr("&Add →"))
        self.remove_button = QPushButton(self.tr("← Re&move"))
        self.up_button = QPushButton(self.tr("Move &up"))
        self.down_button = QPushButton(self.tr("Move &down"))
        self.reset_button = QPushButton(self.tr("Rese&t"))
        buttons = QVBoxLayout()
        for button, slot in (
            (self.add_button, self._add),
            (self.remove_button, self._remove),
            (self.up_button, lambda: self._move(-1)),
            (self.down_button, lambda: self._move(1)),
            (self.reset_button, self.reset),
        ):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, s=slot: s())
            buttons.addWidget(button)
        buttons.addStretch()
        self.addWidget(self.available, 1)
        self.addLayout(buttons)
        self.addWidget(self.shown, 1)
        for found in (self.available, self.shown):
            found.currentRowChanged.connect(lambda _: self._update())
        self.available.itemDoubleClicked.connect(lambda _: self._add())
        self.shown.itemDoubleClicked.connect(lambda _: self._remove())
        self.set_keys(shown)

    def _item(self, key: str) -> QListWidgetItem:
        action = self._actions[key]
        item = QListWidgetItem(action.icon(), action.iconText())
        item.setData(Qt.ItemDataRole.UserRole, key)
        return item

    def set_keys(self, shown: list[str]) -> None:
        self.shown.clear()
        self.available.clear()
        for key in shown:
            if key in self._actions:
                self.shown.addItem(self._item(key))
        for key in self._actions:
            if key not in shown:
                self.available.addItem(self._item(key))
        self.available.setCurrentRow(0)
        self.shown.setCurrentRow(0)
        self._update()

    def keys(self) -> list[str]:
        return [
            self.shown.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.shown.count())
        ]

    def reset(self) -> None:
        self.set_keys(cast("list[str]", DEFAULTS["toolbar"]))

    def _add(self) -> None:
        item = self.available.takeItem(self.available.currentRow())
        if item is not None:
            row = self.shown.currentRow() + 1 if self.shown.currentItem() else self.shown.count()
            self.shown.insertItem(row, item)
            self.shown.setCurrentRow(row)
        self._update()

    def _remove(self) -> None:
        item = self.shown.takeItem(self.shown.currentRow())
        if item is not None:
            order = list(self._actions)
            place = order.index(item.data(Qt.ItemDataRole.UserRole))
            # Back where it belongs among the available ones.
            row = sum(
                order.index(self.available.item(i).data(Qt.ItemDataRole.UserRole)) < place
                for i in range(self.available.count())
            )
            self.available.insertItem(row, item)
            self.available.setCurrentRow(row)
        self._update()

    def _move(self, step: int) -> None:
        row = self.shown.currentRow()
        if 0 <= row + step < self.shown.count():
            item = self.shown.takeItem(row)
            self.shown.insertItem(row + step, item)
            self.shown.setCurrentRow(row + step)
        self._update()

    def _update(self) -> None:
        row = self.shown.currentRow()
        self.add_button.setEnabled(self.available.currentItem() is not None)
        self.remove_button.setEnabled(self.shown.currentItem() is not None)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < self.shown.count() - 1)
