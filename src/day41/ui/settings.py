"""The Settings window."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from day41.core.profiles import ProfileStore
from day41.core.settings import SettingsStore, Values
from day41.ui.dialogs import _ok_cancel, _PathEdit, _plain
from day41.ui.entry_model import escape_text
from day41.ui.profiles import _shown

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


def _choose(combo: QComboBox, value: object) -> None:
    index = combo.findData(value)
    combo.setCurrentIndex(max(index, 0))


class FolderChoice(QGroupBox):
    """Beside what is worked on, or one fixed folder."""

    def __init__(self, title: str, beside: str, folder: str) -> None:
        super().__init__(title)
        self.beside = QRadioButton(beside)
        self.fixed = QRadioButton(self.tr("This folder:"))
        self.path = _PathEdit()
        self.path.set_path(folder)
        self.browse = QPushButton(self.tr("&Browse…"))
        self.browse.setAutoDefault(False)
        self.browse.clicked.connect(lambda _=False: self._browse())
        row = QHBoxLayout()
        row.addWidget(self.fixed)
        row.addWidget(self.path, 1)
        row.addWidget(self.browse)
        layout = QVBoxLayout(self)
        layout.addWidget(self.beside)
        layout.addLayout(row)
        self.fixed.toggled.connect(self._enable)
        (self.fixed if folder else self.beside).setChecked(True)
        self._enable(bool(folder))

    def _enable(self, fixed: bool) -> None:
        self.path.setEnabled(fixed)
        self.browse.setEnabled(fixed)

    def value(self) -> str | None:
        """None: a fixed folder was asked for, but not by its whole path."""
        if not self.fixed.isChecked():
            return ""
        path = os.path.expanduser(self.path.path())
        return path if path.startswith("/") else None

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.title(), self.path.path())
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.fileSelected.connect(self.path.set_path)
        dialog.open()


class SettingsDialog(QDialog):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.w = window
        self.store = SettingsStore()
        values = self.store.load()
        profiles = ProfileStore()
        self.setWindowTitle(self.tr("Settings"))
        self.tabs = QTabWidget()

        form = self._page(self.tr("General"))
        self.language = QComboBox()
        self.language.addItem(self.tr("As the system"), "system")
        self.language.addItem("English", "en")
        self.language.addItem("Svenska", "sv")
        _choose(self.language, values["language"])
        form.addRow(self.tr("Language:"), self.language)
        form.addRow(_plain(self.tr("The language is used the next time Day 41 starts.")))

        form = self._page(self.tr("Compression"))
        self.profile = QComboBox()
        self.profile.addItem(self.tr("(none)"), "")
        for profile in profiles.profiles:
            self.profile.addItem(escape_text(_shown(profile.name)), profile.name)
        _choose(self.profile, profiles.default)
        form.addRow(self.tr("Default profile:"), self.profile)
        self.format = QComboBox()
        for found in window._backend.creatable:
            self.format.addItem(found.name, found.name)
        _choose(self.format, values["format"])
        form.addRow(self.tr("Archive format:"), self.format)
        self.level = QComboBox()
        names = (
            self.tr("Store"),
            self.tr("Fastest"),
            self.tr("Fast"),
            self.tr("Normal"),
            self.tr("Good"),
            self.tr("Best"),
        )
        for level, text in enumerate(names):
            self.level.addItem(text, level)
        _choose(self.level, values["level"])
        form.addRow(self.tr("Compression method:"), self.level)
        self.why = _plain(self.tr("The default profile decides the format and the method."))
        form.addRow(self.why)
        self.profile.currentIndexChanged.connect(lambda _: self._profile_chosen())
        self._profile_chosen()

        page = QWidget()
        layout = QVBoxLayout(page)
        self.add_folder = FolderChoice(
            self.tr("Folder suggested for new archives"),
            self.tr("Beside the files"),
            str(values["add_folder"]),
        )
        self.extract_folder = FolderChoice(
            self.tr("Folder suggested when extracting"),
            self.tr("Beside the archive"),
            str(values["extract_folder"]),
        )
        layout.addWidget(self.add_folder)
        layout.addWidget(self.extract_folder)
        self.error = _plain("")
        layout.addWidget(self.error)
        layout.addStretch()
        self.tabs.addTab(page, self.tr("Paths"))

        form = self._page(self.tr("File list"))
        self.show_hidden = QCheckBox(self.tr("Show hidden files"))
        self.show_hidden.setChecked(bool(values["show_hidden"]))
        self.exact_sizes = QCheckBox(self.tr("Show sizes in bytes"))
        self.exact_sizes.setChecked(bool(values["exact_sizes"]))
        form.addRow(self.show_hidden)
        form.addRow(self.exact_sizes)

        form = self._page(self.tr("Viewer"))
        self.viewer = QComboBox()
        self.viewer.addItem(self.tr("Automatic"), "auto")
        self.viewer.addItem(self.tr("Text"), "text")
        self.viewer.addItem(self.tr("Hex"), "hex")
        _choose(self.viewer, values["viewer"])
        form.addRow(self.tr("The viewer starts in:"), self.viewer)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(_ok_cancel(self))
        self.setMinimumSize(560, 380)
        # Only what the user changes is saved.
        self._shown = self._values()
        self._default = self.profile.currentData()

    def _page(self, title: str) -> QFormLayout:
        page = QWidget()
        form = QFormLayout(page)
        self.tabs.addTab(page, title)
        return form

    def _profile_chosen(self) -> None:
        chosen = bool(self.profile.currentData())
        self.format.setEnabled(not chosen)
        self.level.setEnabled(not chosen)
        self.why.setVisible(chosen)

    def _values(self) -> Values:
        found: Values = {
            "language": self.language.currentData(),
            "level": self.level.currentData(),
            "show_hidden": self.show_hidden.isChecked(),
            "exact_sizes": self.exact_sizes.isChecked(),
            "viewer": self.viewer.currentData(),
        }
        if self.format.count():
            found["format"] = self.format.currentData()
        for key, choice in (
            ("add_folder", self.add_folder),
            ("extract_folder", self.extract_folder),
        ):
            folder = choice.value()
            if folder is not None:
                found[key] = folder
        return found

    def accept(self) -> None:
        if self.add_folder.value() is None or self.extract_folder.value() is None:
            self.error.setText(self.tr("Give the whole path of the folder."))
            self.tabs.setCurrentIndex(2)
            return
        changes = {k: v for k, v in self._values().items() if self._shown.get(k) != v}
        default = self.profile.currentData()
        try:
            if changes:
                self.store.save(changes)
            if default != self._default:
                ProfileStore().set_default(default)
        except OSError:
            self.w._tell(self.tr("Settings"), self.tr("The settings could not be saved."))
        if "show_hidden" in changes:
            self.w.hidden_action.setChecked(bool(changes["show_hidden"]))
        if "exact_sizes" in changes:
            self.w.set_exact_sizes(bool(changes["exact_sizes"]))
        super().accept()
