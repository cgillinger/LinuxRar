"""The "Profiles…" menu of the Add dialog, and the dialogs behind it."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from day41.core.profiles import BOOLS, NAME_LIMIT, ProfileStore, Settings, builtin
from day41.ui.dialogs import _ok_cancel, _plain
from day41.ui.entry_model import escape_text

if TYPE_CHECKING:
    from day41.ui.add_dialog import AddDialog

_COMBOS = {
    "format": "format",  # first: the format decides what the others can be
    "level": "level",
    "dictionary": "dictionary",
    "unit": "unit",
    "mode": "mode",
    "quick": "quick",
    "long_range": "long_range",
    "paths": "paths",
    "delete_mode": "delete_mode",
    "precision": "precision",
    "newer_unit": "newer_unit",
    "older_unit": "older_unit",
}
_SPINS = (
    "percent",
    "recovery_volumes",
    "threads",
    "version_count",
    "newer_number",
    "older_number",
)
_LINES = {
    "volume": "volume",
    "exclude": "exclude",
    "store_only": "store_only",
    "mask": "mask_edit",
}


def read_settings(dialog: AddDialog) -> Settings:
    found: Settings = {key: getattr(dialog, key).isChecked() for key in BOOLS}
    found.update({key: getattr(dialog, name).currentData() for key, name in _COMBOS.items()})
    found.update({key: getattr(dialog, key).value() for key in _SPINS})
    found.update({key: getattr(dialog, name).text() for key, name in _LINES.items()})
    return found


def apply_settings(dialog: AddDialog, settings: Settings) -> None:
    """Through the widgets, so that the dialog's own rules still hold."""
    for key, name in _COMBOS.items():
        combo = getattr(dialog, name)
        # A format that isn't offered is not found; an existing archive keeps its own.
        usable = key in settings and not (dialog.existing and key == "format")
        index = combo.findData(settings[key]) if usable else -1
        if index >= 0:
            combo.setCurrentIndex(index)
    for key, name in _LINES.items():
        if key in settings:
            getattr(dialog, name).setText(str(settings[key]))
    for key in _SPINS:
        if key in settings:
            getattr(dialog, key).setValue(int(settings[key]))
    for key in BOOLS:
        box = getattr(dialog, key)
        # "each" and "by_mask" mean nothing for an existing archive.
        if key in settings and not (dialog.existing and key in ("each", "by_mask")):
            box.setChecked(bool(settings[key]))
    # Last: a profile must not delete files that the other settings leave out.
    dialog._update_state()


class SaveProfileDialog(QDialog):
    def __init__(self, parent: AddDialog) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Profile parameters"))
        self.name = QLineEdit()
        self.name.setMaxLength(NAME_LIMIT)
        self.default = QCheckBox(self.tr("Set profile as &default"))
        layout = QVBoxLayout(self)
        layout.addWidget(_plain(self.tr("Profile name:")))
        layout.addWidget(self.name)
        layout.addWidget(self.default)
        layout.addWidget(_plain(self.tr("Passwords are never saved in a profile.")))
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(380)

    def accept(self) -> None:
        if self.name.text().strip():
            super().accept()


class OrganizeDialog(QDialog):
    def __init__(
        self, store: ProfileStore, save: Callable[[Callable[[], object]], None], parent: QDialog
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._save = save
        self.setWindowTitle(self.tr("Organize profiles"))
        self.list = QListWidget()
        self.name = QLineEdit()
        self.name.setMaxLength(NAME_LIMIT)
        self.rename_button = QPushButton(self.tr("&Rename"))
        self.delete_button = QPushButton(self.tr("De&lete"))
        self.default_button = QPushButton(self.tr("Set as &default"))
        self.close_button = QPushButton(self.tr("Close"))
        row = QHBoxLayout()
        for button in (
            self.rename_button,
            self.delete_button,
            self.default_button,
            self.close_button,
        ):
            button.setAutoDefault(False)
            row.addWidget(button)
        layout = QVBoxLayout(self)
        for widget in (self.list, self.name):
            layout.addWidget(widget)
        layout.addLayout(row)
        self.rename_button.clicked.connect(lambda _=False: self._rename())
        self.delete_button.clicked.connect(lambda _=False: self._delete())
        self.default_button.clicked.connect(lambda _=False: self._default())
        self.close_button.clicked.connect(self.accept)
        self.list.currentRowChanged.connect(lambda _: self._chosen())
        self._fill(0)
        self.resize(460, 320)

    def _fill(self, row: int) -> None:
        self.list.clear()
        for profile in self.store.profiles:
            text = escape_text(_shown(profile.name))
            if profile.name == self.store.default:
                text = self.tr("{name} (default)").format(name=text)
            self.list.addItem(text)
        self.list.setCurrentRow(min(row, len(self.store.profiles) - 1))
        self._chosen()

    def current(self) -> str:
        row = self.list.currentRow()
        return self.store.profiles[row].name if 0 <= row < len(self.store.profiles) else ""

    def _chosen(self) -> None:
        self.name.setText(_shown(self.current()))
        for button in (self.rename_button, self.delete_button, self.default_button):
            button.setEnabled(bool(self.current()))

    def _rename(self) -> None:
        old, new, row = self.current(), self.name.text().strip(), self.list.currentRow()
        if new != old and new == _shown(old):
            return
        self._save(lambda: self.store.rename(old, new))
        self._fill(row)

    def _delete(self) -> None:
        name, row = self.current(), self.list.currentRow()
        self._save(lambda: self.store.delete(name))
        self._fill(row)

    def _default(self) -> None:
        name, row = self.current(), self.list.currentRow()
        # A second press removes the default status, as in WinRAR.
        self._save(lambda: self.store.set_default("" if name == self.store.default else name))
        self._fill(row)


def _shown(name: str) -> str:
    """The predefined profiles are stored in English and shown translated."""
    if name in {profile.name for profile in builtin()}:
        return QCoreApplication.translate("profiles", name)
    return name


class Profiles:
    """What the Add dialog needs: the button, its menu and the default."""

    def __init__(self, dialog: AddDialog, store: ProfileStore) -> None:
        self.dialog = dialog
        self.store = store
        self.save_dialog: SaveProfileDialog | None = None
        self.organize_dialog: OrganizeDialog | None = None
        self.button = QPushButton(dialog.tr("Pro&files…"))
        self.button.setAutoDefault(False)
        self.menu = QMenu(self.button)
        self.button.setMenu(self.menu)
        self.menu.aboutToShow.connect(self.fill_menu)
        self.fill_menu()

    def apply_default(self) -> None:
        profile = self.store.get(self.store.default)
        if profile is not None:
            apply_settings(self.dialog, profile.settings)

    def fill_menu(self) -> None:
        self.menu.clear()
        self.menu.addAction(
            self.dialog.tr("Save current settings to a new profile…"), self.save_new
        )
        self.menu.addAction(self.dialog.tr("Organize profiles…"), self.organize)
        self.menu.addSeparator()
        for profile in self.store.profiles:
            text = escape_text(_shown(profile.name)).replace("&", "&&")
            action = self.menu.addAction(text)
            action.triggered.connect(
                lambda _=False, s=profile.settings: apply_settings(self.dialog, s)
            )

    def _save(self, change: Callable[[], object]) -> None:
        try:
            change()
        except OSError:
            self.dialog.error.setText(self.dialog.tr("The profiles could not be saved."))

    def save_new(self) -> None:
        box = SaveProfileDialog(self.dialog)
        self.save_dialog = box

        def finished(result: int) -> None:
            if result == QDialog.DialogCode.Accepted:
                name, default = box.name.text().strip(), box.default.isChecked()
                settings = read_settings(self.dialog)
                self._save(lambda: self.store.add(name, settings, default))
            box.deleteLater()

        box.finished.connect(finished)
        box.open()

    def organize(self) -> None:
        self.organize_dialog = OrganizeDialog(self.store, self._save, self.dialog)
        self.organize_dialog.open()
