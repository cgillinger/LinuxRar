"""The Favorites menu, its organise dialog, and the recent archives in the File menu.

Names and paths are hostile text: they are shown escaped, and "&" is not a mnemonic.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from day41.core.places import Favorite, PlacesStore
from day41.ui.dialogs import _ok_cancel, _plain
from day41.ui.entry_model import escape_text

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

SHOWN_HISTORY = 10
_SHOWN_LENGTH = 60
_KEYS = "1234567890"  # the shortcuts of the first ten favorites


def menu_text(text: str) -> str:
    """Escaped, at most 60 characters with the middle left out, and no mnemonic."""
    shown = escape_text(text)
    if len(shown) > _SHOWN_LENGTH:
        head = _SHOWN_LENGTH // 3
        shown = f"{shown[:head]}…{shown[head + 1 - _SHOWN_LENGTH :]}"
    return shown.replace("&", "&&")


class OrganiseDialog(QDialog):
    """Rename, reorder and remove. Nothing is stored before OK."""

    def __init__(self, favorites: list[Favorite], parent: MainWindow) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Organise favorites"))
        self.resize(520, 360)
        self.list = QListWidget()
        for favorite in favorites:
            item = QListWidgetItem(escape_text(favorite["name"]))
            item.setData(Qt.ItemDataRole.UserRole, (favorite["name"], favorite["path"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            self.list.addItem(item)
        self.path = _plain("")
        self.rename_button = QPushButton(self.tr("&Rename"))
        self.up_button = QPushButton(self.tr("Move &up"))
        self.down_button = QPushButton(self.tr("Move &down"))
        self.remove_button = QPushButton(self.tr("Re&move"))
        self.rename_button.clicked.connect(lambda _=False: self._rename())
        self.up_button.clicked.connect(lambda _=False: self._move(-1))
        self.down_button.clicked.connect(lambda _=False: self._move(1))
        self.remove_button.clicked.connect(lambda _=False: self._remove())
        buttons = QVBoxLayout()
        for button in (self.rename_button, self.up_button, self.down_button, self.remove_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.addStretch()
        row = QHBoxLayout()
        row.addWidget(self.list, 1)
        row.addLayout(buttons)
        layout = QVBoxLayout(self)
        layout.addLayout(row, 1)
        layout.addWidget(self.path)
        layout.addWidget(_ok_cancel(self))
        self.list.currentRowChanged.connect(lambda _: self._update())
        self.list.setCurrentRow(0)
        self._update()

    def _update(self) -> None:
        row, item = self.list.currentRow(), self.list.currentItem()
        self.path.setText(escape_text(item.data(Qt.ItemDataRole.UserRole)[1]) if item else "")
        self.rename_button.setEnabled(item is not None)
        self.remove_button.setEnabled(item is not None)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < self.list.count() - 1)

    def _rename(self) -> None:
        item = self.list.currentItem()
        if item is not None:
            self.list.editItem(item)

    def _move(self, step: int) -> None:
        row = self.list.currentRow()
        if 0 <= row + step < self.list.count():
            item = self.list.takeItem(row)
            self.list.insertItem(row + step, item)
            self.list.setCurrentRow(row + step)
            self._update()

    def _remove(self) -> None:
        self.list.takeItem(self.list.currentRow())
        self._update()

    def favorites(self) -> list[Favorite]:
        found = []
        for row in range(self.list.count()):
            item = self.list.item(row)
            name, path = item.data(Qt.ItemDataRole.UserRole)
            # A name that was not edited is kept exactly, not as it is shown.
            if item.text().strip() and item.text() != escape_text(name):
                name = item.text().strip()
            found.append({"name": name, "path": path})
        return found


class Favorites(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        self.dialog: OrganiseDialog | None = None
        self.add_action = QAction(self.tr("&Add to favorites"), window)
        self.add_action.setShortcut(QKeySequence("Ctrl+F"))
        self.add_action.triggered.connect(lambda _=False: self.add())
        self.organise_action = QAction(self.tr("&Organise favorites…"), window)
        self.organise_action.triggered.connect(lambda _=False: self.organise())
        self.clear_action = QAction(self.tr("&Clear history"), window)
        self.clear_action.triggered.connect(lambda _=False: self.clear_history())
        self.favorite_actions: list[QAction] = []
        self.history_actions: list[QAction] = []

    def fill_menu(self, menu: QMenu) -> None:
        self._menu = menu
        menu.addActions([self.add_action, self.organise_action])
        self._separator = menu.addSeparator()
        menu.aboutToShow.connect(self._show_favorites)
        self._show_favorites()

    def fill_history(self, menu: QMenu, before: QAction) -> None:
        """The recent archives, in a section of their own above ``before``."""
        self._file_menu = menu
        self._history_start = menu.insertSeparator(before)
        menu.insertAction(before, self.clear_action)
        self._history_end = menu.insertSeparator(before)
        menu.aboutToShow.connect(self._show_history)
        self._show_history()

    def _drop(self, menu: QMenu, actions: list[QAction]) -> None:
        for action in actions:
            action.setShortcuts([])
            menu.removeAction(action)
            action.deleteLater()
        actions.clear()

    def _entry(self, text: str, path: str) -> QAction:
        action = QAction(text, self)
        action.triggered.connect(lambda _=False: self._window.open_path(path))
        return action

    def _show_favorites(self) -> None:
        self._drop(self._menu, self.favorite_actions)
        for number, favorite in enumerate(PlacesStore().load().favorites):
            action = self._entry(menu_text(favorite["name"]), favorite["path"])
            if number < len(_KEYS):
                action.setShortcut(QKeySequence(f"Ctrl+{_KEYS[number]}"))
            self.favorite_actions.append(action)
        self._menu.addActions(self.favorite_actions)
        self._separator.setVisible(bool(self.favorite_actions))

    def reload(self) -> None:
        """Take the stored favorites again, shortcuts included."""
        self._show_favorites()

    def _show_history(self) -> None:
        self._drop(self._file_menu, self.history_actions)
        for path in PlacesStore().load().history[:SHOWN_HISTORY]:
            self.history_actions.append(self._entry(menu_text(path), path))
        self._file_menu.insertActions(self.clear_action, self.history_actions)
        for action in (self._history_start, self.clear_action):
            action.setVisible(bool(self.history_actions))

    def add(self) -> None:
        """The open archive, or the folder shown."""
        window = self._window
        path = window.archive or window.cwd
        if not path:
            return
        try:
            added = PlacesStore().add_favorite(os.path.basename(path) or path, path)
        except OSError:
            added = False
        if not added:
            self._failed()
            return
        self._show_favorites()
        text = self.tr("{name} is in the favorites.")
        window.status.setText(text.format(name=escape_text(os.path.basename(path) or path)))

    def organise(self) -> None:
        if self.dialog is not None:
            return
        dialog = OrganiseDialog(PlacesStore().load().favorites, self._window)
        self.dialog = dialog

        def finished(result: int) -> None:
            self.dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                return
            try:
                PlacesStore().set_favorites(dialog.favorites())
            except OSError:
                self._failed()
            self._show_favorites()

        dialog.finished.connect(finished)
        dialog.open()

    def opened(self, archive: str) -> None:
        """An archive was listed. A history that cannot be saved is not worth a dialog."""
        try:
            PlacesStore().remember(archive)
        except OSError:
            return
        self._show_history()

    def clear_history(self) -> None:
        try:
            PlacesStore().clear_history()
        except OSError:
            self._failed()
        self._show_history()

    def _failed(self) -> None:
        self._window._tell(self.tr("Favorites"), self.tr("The favorites could not be saved."))
