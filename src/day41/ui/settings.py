"""The Settings window."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, cast

import shiboken6
from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from day41.core import errorlog, integration, transfer
from day41.core.profiles import ProfileStore
from day41.core.settings import MASKS, SettingsStore, Values, sound_mask
from day41.process import landlock
from day41.ui.dialogs import _ok_cancel, _PathEdit, _plain
from day41.ui.entry_model import escape_text
from day41.ui.profiles import _shown
from day41.ui.theme import apply_theme, has_fusion
from day41.ui.toolbar import ToolbarChooser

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
        self.theme = QComboBox()
        self.theme.addItem(self.tr("System"), "system")
        self.theme.addItem(self.tr("Light"), "light")
        self.theme.addItem(self.tr("Dark"), "dark")
        if has_fusion():
            self.theme.addItem("Fusion", "fusion")
        _choose(self.theme, values["theme"])
        form.addRow(self.tr("Theme:"), self.theme)
        self.error_log = QCheckBox(self.tr("Log errors to a file"))
        self.error_log.setChecked(bool(values["error_log"]))
        self.open_log = QPushButton(self.tr("Open error log"))
        self.open_log.setAutoDefault(False)
        self.open_log.clicked.connect(lambda _=False: self._open_log())
        row = QHBoxLayout()
        row.addWidget(self.error_log)
        row.addStretch()
        row.addWidget(self.open_log)
        form.addRow(row)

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

        self._security_page(values)
        self._integration_page()
        self._toolbar_page(values)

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

    def _security_page(self, values: Values) -> None:
        form = self._page(self.tr("Security"))
        self._security = self.tabs.count() - 1
        confirm = QCheckBox(self.tr("Ask before deleting files on disk"))
        confirm.setChecked(True)
        confirm.setEnabled(False)
        form.addRow(confirm)
        form.addRow(_plain(self.tr("Always on: Delete and Shift+Del ask first.")))
        form.addRow(_plain(self.tr("Files that are never extracted")))
        self.skip_masks = QPlainTextEdit()
        masks = values["skip_masks"]
        self.skip_masks.setPlainText("\n".join(masks) if isinstance(masks, list) else "")
        self.skip_masks.setTabChangesFocus(True)
        self.skip_masks.setMaximumHeight(80)
        form.addRow(self.skip_masks)
        explanation = self.tr(
            "One mask per line, such as *.exe. Extract leaves matching files out; "
            "viewing, dragging and copying are not affected."
        )
        self.masks_help = _plain(explanation)
        form.addRow(self.masks_help)
        if landlock.supported():
            sandbox = self.tr("Sandbox for the engines (Landlock): active")
        else:
            sandbox = self.tr("Sandbox for the engines (Landlock): not available on this kernel")
        for text in (
            sandbox,
            self.tr("Disk write limit: extraction is stopped before it fills the disk."),
            self.tr("No absolute paths or links that lead outside the target folder."),
        ):
            form.addRow(_plain(text))

    def _toolbar_page(self, values: Values) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        shown = cast("list[str]", values["toolbar"])
        self.buttons = ToolbarChooser(self.w.toolbar_layout.actions(), shown)
        layout.addLayout(self.buttons)
        form = QFormLayout()
        self.toolbar_icons = QComboBox()
        self.toolbar_icons.addItem(self.tr("Large icons"), "large")
        self.toolbar_icons.addItem(self.tr("Small icons"), "small")
        _choose(self.toolbar_icons, values["toolbar_icons"])
        form.addRow(self.tr("Icon size:"), self.toolbar_icons)
        self.toolbar_text = QComboBox()
        self.toolbar_text.addItem(self.tr("Text under icons"), "under")
        self.toolbar_text.addItem(self.tr("Icons only"), "icons")
        _choose(self.toolbar_text, values["toolbar_text"])
        form.addRow(self.tr("Buttons show:"), self.toolbar_text)
        layout.addLayout(form)
        self.tabs.addTab(page, self.tr("Toolbar"))

    def _integration_page(self) -> None:
        form = self._page(self.tr("Integration"))
        self.opens: dict[str, QCheckBox] = {}
        self._opened: set[str] = set()
        keep = self.tr(
            "Ticking makes Day 41 the default when you press OK. Unticking changes "
            "nothing, since Day 41 does not know what to restore."
        )
        for kind in integration.TYPES:
            box = QCheckBox(self.tr("Open with Day 41") + f": {kind}")
            box.setEnabled(False)
            box.setToolTip(keep)
            self.opens[kind] = box
            form.addRow(box)
        self.opens_note = _plain("")
        self.opens_note.hide()
        form.addRow(self.opens_note)
        installed, missing = self.tr("installed"), self.tr("not installed")
        for name, found in (
            (self.tr("Dolphin service menu:"), integration.dolphin_menu_installed()),
            (self.tr("Nautilus extension:"), integration.nautilus_menu_installed()),
        ):
            form.addRow(name, _plain(installed if found else missing))
        self.w.background.run(integration.defaults, self._show_defaults)

    def _show_defaults(self, found: object) -> None:
        if not shiboken6.isValid(self):
            return
        if not isinstance(found, dict):
            text = self.tr("xdg-mime is missing or does not answer: install xdg-utils.")
            self.opens_note.setText(text)
            self.opens_note.show()
            return
        for kind, box in self.opens.items():
            if found.get(kind):
                self._opened.add(kind)
                box.setChecked(True)
            box.setEnabled(True)

    def _make_default(self) -> None:
        kinds = [
            kind for kind, box in self.opens.items() if box.isChecked() and kind not in self._opened
        ]
        if not kinds:
            return
        window, title = self.w, self.tr("Settings")
        text = self.tr("Day 41 could not be made the default for these file types.")

        def done(failed: object) -> None:
            if failed:
                details = "\n".join(failed) if isinstance(failed, list) else ""
                window._tell(title, text, details)

        window.background.run(lambda: integration.make_default(kinds), done)

    def _open_log(self) -> None:
        path = errorlog.log_file()
        if not path.is_file():
            self.w._tell(self.tr("Settings"), self.tr("No errors have been logged."))
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.w._tell(self.tr("Settings"), self.tr("The error log could not be opened."))

    def _masks(self) -> list[str]:
        lines = (line.strip() for line in self.skip_masks.toPlainText().splitlines())
        return [line for line in lines if line]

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
            "error_log": self.error_log.isChecked(),
            "skip_masks": self._masks(),
            "theme": self.theme.currentData(),
            "toolbar": self.buttons.keys(),
            "toolbar_icons": self.toolbar_icons.currentData(),
            "toolbar_text": self.toolbar_text.currentData(),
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
        masks = self._masks()
        if len(masks) > MASKS or not all(map(sound_mask, masks)):
            # A list that is not sound would be dropped as a whole when saved.
            self.masks_help.setText(self.tr("At most 100 masks, of file names without “/”."))
            self.tabs.setCurrentIndex(self._security)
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
        if "theme" in changes:
            apply_theme(str(changes["theme"]))
        if changes.keys() & {"toolbar", "toolbar_icons", "toolbar_text"}:
            self.w.toolbar_layout.apply()
        self._make_default()
        super().accept()


def transfer_actions(window: MainWindow) -> list[QAction]:
    """File → Export settings and Import settings."""
    found = []
    for text, slot in (
        (window.tr("Export settings…"), _export),
        (window.tr("Import settings…"), _import),
    ):
        action = QAction(text, window)
        action.triggered.connect(lambda _=False, s=slot: s(window))
        found.append(action)
    return found


def _file_dialog(window: MainWindow, title: str) -> QFileDialog:
    dialog = QFileDialog(window, title)
    dialog.setNameFilter(window.tr("JSON files (*.json)"))
    window.file_dialog = dialog
    return dialog


def _export(window: MainWindow) -> None:
    dialog = _file_dialog(window, window.tr("Export settings"))
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setDefaultSuffix("json")
    dialog.selectFile("day41-settings.json")

    def chosen(path: str) -> None:
        try:
            transfer.export_to(Path(path))
        except OSError:
            text = window.tr("The settings could not be exported.")
            window._tell(window.tr("Export settings"), text)

    dialog.fileSelected.connect(chosen)
    dialog.open()


def _import(window: MainWindow) -> None:
    dialog = _file_dialog(window, window.tr("Import settings"))
    dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    dialog.fileSelected.connect(lambda path: _confirm_import(window, Path(path)))
    dialog.open()


def _confirm_import(window: MainWindow, path: Path) -> None:
    title = window.tr("Import settings")
    try:
        found = transfer.read(path)
    except (OSError, ValueError):
        window._tell(title, window.tr("This is not a settings file that Day 41 can read."))
        return
    text = window.tr(
        "Replace the current settings, profiles and favorites with those in the file? "
        "The language is used the next time Day 41 starts."
    )
    if found.dropped:
        left_out = window.tr("{count} values that are not understood will be left out.")
        text += "\n\n" + left_out.format(count=found.dropped)
    window._ask(title, text, lambda: _apply_import(window, found))


def _apply_import(window: MainWindow, found: transfer.Imported) -> None:
    try:
        transfer.apply(found)
    except OSError:
        text = window.tr("The settings could not be saved.")
        window._tell(window.tr("Import settings"), text)
    # What was saved, also after a failure part of the way.
    _apply_live(window)


def _apply_live(window: MainWindow) -> None:
    values = SettingsStore().load()
    apply_theme(str(values["theme"]))
    window.hidden_action.setChecked(bool(values["show_hidden"]))
    window.set_exact_sizes(bool(values["exact_sizes"]))
    window.navigation.tree_action.setChecked(bool(values["folder_tree"]))
    window.flat_action.setChecked(bool(values["flat_view"]))
    window.comment_pane_action.setChecked(bool(values["comment_pane"]))
    listed = window.list_action if values["list_view"] else window.details_action
    listed.setChecked(True)
    window.columns.reload()
    window.favorites.reload()  # and with it Ctrl+1 to Ctrl+0
    window.toolbar_layout.apply()
