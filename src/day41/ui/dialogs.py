"""The Add, Extract and overwrite dialogs."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from day41.core.operations import (
    Conflict,
    CreateOptions,
    Decision,
    ExtractOptions,
    Overwrite,
    UpdateMode,
)
from day41.ui.entry_model import escape_text, format_size, format_time

_KB, _MB, _GB = 1024, 1024**2, 1024**3
DICTIONARIES = [128 * _KB << n for n in range(16)]  # 128 KB to 4 GB
_FOLDER_LIMIT = 2000
_PATH = Qt.ItemDataRole.UserRole


def _plain(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _ok_cancel(dialog: QDialog) -> QDialogButtonBox:
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


class _PathEdit(QLineEdit):
    """Shows a path escaped, but gives back the exact one if it was not edited."""

    def set_path(self, path: str) -> None:
        self._path, self._shown = path, escape_text(path)
        self.setText(self._shown)

    def path(self) -> str:
        return self._path if self.text() == self._shown else self.text()


class AddDialog(QDialog):
    def __init__(
        self,
        archive: Path,
        sources: list[Path],
        folder: str,
        recovery: bool = True,
        existing: bool = False,
        parent: QWidget | None = None,
        volumes: bool = True,
    ) -> None:
        super().__init__(parent)
        self.sources = sources
        self.folder = folder
        self.setWindowTitle(self.tr("Archive name and parameters"))
        self.tabs = QTabWidget()

        general = QWidget()
        form = QFormLayout(general)
        self.name = _PathEdit()
        self.name.set_path(str(archive))
        self.name.setReadOnly(existing)
        browse = QPushButton(self.tr("&Browse…"))
        browse.setAutoDefault(False)
        browse.setEnabled(not existing)
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.name, 1)
        row.addWidget(browse)
        form.addRow(self.tr("Archive name:"), row)
        self.level = QComboBox()
        for level, text in enumerate(
            (
                self.tr("Store"),
                self.tr("Fastest"),
                self.tr("Fast"),
                self.tr("Normal"),
                self.tr("Good"),
                self.tr("Best"),
            )
        ):
            self.level.addItem(text, level)
        self.level.setCurrentIndex(3)
        form.addRow(self.tr("Compression method:"), self.level)
        self.dictionary = QComboBox()
        self.dictionary.addItem(self.tr("Default"), 0)
        for size in DICTIONARIES:
            unit, name = (_GB, "GB") if size >= _GB else (_MB, "MB") if size >= _MB else (_KB, "KB")
            self.dictionary.addItem(f"{size // unit} {name}", size // _KB)
        form.addRow(self.tr("Dictionary size:"), self.dictionary)
        self.memory = _plain("")
        form.addRow("", self.memory)
        self.dictionary.currentIndexChanged.connect(self._estimate)
        self.volume = QLineEdit()
        self.unit = QComboBox()
        for text, factor in (("B", 1), ("KB", _KB), ("MB", _MB), ("GB", _GB)):
            self.unit.addItem(text, factor)
        self.unit.setCurrentIndex(2)
        row = QHBoxLayout()
        row.addWidget(self.volume, 1)
        row.addWidget(self.unit)
        form.addRow(self.tr("Split to volumes, size:"), row)
        self.recovery_volumes = QSpinBox()
        self.recovery_volumes.setRange(0, 999)
        self.recovery_volumes.setEnabled(False)
        self.volume.textChanged.connect(lambda t: self.recovery_volumes.setEnabled(bool(t.strip())))
        if volumes:
            form.addRow(self.tr("Recovery volumes:"), self.recovery_volumes)
        self.mode = QComboBox()
        for text, mode in (
            (self.tr("Add and replace files"), UpdateMode.ADD_REPLACE),
            (self.tr("Add and update files"), UpdateMode.ADD_UPDATE),
            (self.tr("Freshen existing files only"), UpdateMode.FRESHEN),
        ):
            self.mode.addItem(text, mode.value)
        form.addRow(self.tr("Update mode:"), self.mode)
        self.solid = QCheckBox(self.tr("Create &solid archive"))
        self.recovery = QCheckBox(self.tr("Add &recovery record"))
        self.percent = QSpinBox()
        self.percent.setRange(1, 100)
        self.percent.setValue(3)
        self.percent.setSuffix(" %")
        self.percent.setEnabled(False)
        self.recovery.toggled.connect(self.percent.setEnabled)
        self.test = QCheckBox(self.tr("&Test archived files"))
        form.addRow(self.solid)
        row = QHBoxLayout()
        row.addWidget(self.recovery)
        row.addWidget(self.percent)
        row.addStretch()
        form.addRow(row)
        self.recovery.setVisible(recovery)
        self.percent.setVisible(recovery)
        form.addRow(self.test)
        self.tabs.addTab(general, self.tr("General"))

        advanced = QWidget()
        form = QFormLayout(advanced)
        group = QGroupBox(self.tr("Set password"))
        inner = QFormLayout(group)
        self.password = QLineEdit()
        self.repeat = QLineEdit()
        for edit in (self.password, self.repeat):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_password = QCheckBox(self.tr("S&how password"))
        self.show_password.toggled.connect(self._toggle)
        self.encrypt_names = QCheckBox(self.tr("Encrypt file &names"))
        self.encrypt_names.setEnabled(False)
        self.password.textChanged.connect(lambda t: self.encrypt_names.setEnabled(bool(t)))
        inner.addRow(self.tr("Enter password:"), self.password)
        inner.addRow(self.tr("Reenter password:"), self.repeat)
        inner.addRow(self.show_password)
        inner.addRow(self.encrypt_names)
        form.addRow(group)
        self.tabs.addTab(advanced, self.tr("Advanced"))

        self.error = _plain("")
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.error)
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(520)
        self._estimate()

    def _toggle(self, shown: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        self.password.setEchoMode(mode)
        self.repeat.setEchoMode(mode)

    def _estimate(self) -> None:
        """From RARLAB's manual: roughly 7 times the dictionary at 1 GB, less above."""
        size = self.dictionary.currentData() * _KB
        if not size:
            text = ""
        elif size <= _GB:
            text = self.tr("Memory needed to compress, rough estimate: {size}").format(
                size=format_size(7 * size)
            )
        else:
            text = self.tr("Memory needed to compress, rough estimate: up to {size}").format(
                size=format_size(7 * size)
            )
        self.memory.setText(text)

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.tr("Archive name"))
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setOption(QFileDialog.Option.DontConfirmOverwrite)
        dialog.setNameFilters([self.tr("RAR archives (*.rar)")])
        dialog.setDirectory(os.path.dirname(self.name.path()) or self.folder)
        dialog.fileSelected.connect(self.name.set_path)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def archive_path(self) -> Path:
        text = os.path.expanduser(self.name.path())
        if not text.lower().endswith(".rar"):
            text += ".rar"
        return Path(self.folder, text)

    def _volume_bytes(self) -> int | None:
        """None for no volumes. Raises ``ValueError`` on nonsense."""
        text = self.volume.text().strip().replace(",", ".")
        if not text:
            return None
        size = int(float(text) * self.unit.currentData())
        if size <= 0:
            raise ValueError(text)
        return size

    def problem(self) -> str:
        if os.path.basename(self.name.path()).lower() in ("", ".rar"):
            return self.tr("Enter an archive name.")
        try:
            self._volume_bytes()
        except (ValueError, OverflowError):
            return self.tr("The volume size is not a valid number.")
        if self.password.text() != self.repeat.text():
            return self.tr("The passwords do not match.")
        return ""

    def accept(self) -> None:
        self.error.setText(self.problem())
        if not self.error.text():
            super().accept()

    def options(self) -> CreateOptions:
        size = self.dictionary.currentData() * _KB
        password = self.password.text() or None
        volume_bytes = self._volume_bytes()
        count = self.recovery_volumes.value() if volume_bytes else 0
        return CreateOptions(
            archive=self.archive_path(),
            sources=list(self.sources),
            level=self.level.currentData(),
            dictionary_bytes=size or None,
            solid=self.solid.isChecked(),
            volume_bytes=volume_bytes,
            recovery_volumes=count or None,
            recovery_percent=self.percent.value() if self.recovery.isChecked() else None,
            update_mode=UpdateMode(self.mode.currentData()),
            test_after=self.test.isChecked(),
            encrypt_names=password is not None and self.encrypt_names.isChecked(),
            password=password,
        )


def subfolders(path: str) -> list[str]:
    """Blocking. Names of the visible folders directly below ``path``."""
    names = []
    with os.scandir(path) as found:
        for item in found:
            try:
                if not item.name.startswith(".") and item.is_dir():
                    names.append(item.name)
            except OSError:
                continue
            if len(names) >= _FOLDER_LIMIT:
                break
    return sorted(names, key=str.casefold)


class ExtractDialog(QDialog):
    def __init__(self, destination: str, parent: QWidget | None = None) -> None:
        # Imported here: jobs imports this module.
        from day41.ui.jobs import Background

        super().__init__(parent)
        self.setWindowTitle(self.tr("Extraction path and options"))
        self._background = Background(self)
        self.destination = _PathEdit()
        self.destination.set_path(destination)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._load)
        self.tree.currentItemChanged.connect(self._chosen)
        # Folders on the way to the destination are opened as they are read.
        self._reveal = os.path.dirname(destination)
        root = self._item("/", "/")
        self.tree.addTopLevelItem(root)
        root.setExpanded(True)

        self.overwrite = QButtonGroup(self)
        modes = QGroupBox(self.tr("Overwrite mode"))
        column = QVBoxLayout(modes)
        for text, mode in (
            (self.tr("As&k before overwrite"), Overwrite.ASK),
            (self.tr("Overwrite &without prompt"), Overwrite.REPLACE),
            (self.tr("&Skip existing files"), Overwrite.SKIP),
            (self.tr("Rename auto&matically"), Overwrite.RENAME),
        ):
            button = QRadioButton(text)
            self.overwrite.addButton(button, mode.value)
            column.addWidget(button)
        self.overwrite.button(Overwrite.ASK.value).setChecked(True)
        self.keep_broken = QCheckBox(self.tr("Keep broken f&iles"))
        self.show_folder = QCheckBox(self.tr("Show the folder when &done"))

        options = QVBoxLayout()
        options.addWidget(modes)
        options.addWidget(self.keep_broken)
        options.addWidget(self.show_folder)
        options.addStretch()
        middle = QHBoxLayout()
        middle.addWidget(self.tree, 1)
        middle.addLayout(options)
        layout = QVBoxLayout(self)
        layout.addWidget(_plain(self.tr("Destination path:")))
        layout.addWidget(self.destination)
        layout.addLayout(middle, 1)
        layout.addWidget(_ok_cancel(self))
        self.resize(640, 440)

    def _item(self, name: str, path: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem([escape_text(name)])
        item.setData(0, _PATH, os.fsencode(path))  # survives names that are not UTF-8
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _load(self, item: QTreeWidgetItem) -> None:
        if item.childCount() or item.data(0, _PATH + 1):
            return
        item.setData(0, _PATH + 1, True)
        path = os.fsdecode(bytes(item.data(0, _PATH)))

        def loaded(names: object) -> None:
            if not isinstance(names, list) or not names:
                item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
                return
            for name in names:
                child = self._item(name, os.path.join(path, name))
                item.addChild(child)
                full = os.path.join(path, name)
                if self._reveal == full or self._reveal.startswith(full + "/"):
                    child.setExpanded(True)
                    if self._reveal == full:
                        self.tree.scrollToItem(child)

        self._background.run(lambda: subfolders(path), loaded)

    def _chosen(self, item: QTreeWidgetItem | None) -> None:
        if item is not None:
            self.destination.set_path(os.fsdecode(bytes(item.data(0, _PATH))))

    def accept(self) -> None:
        if self.destination.path().strip():
            super().accept()

    def options(self, archive: Path, entries: list[str] | None) -> ExtractOptions:
        text = os.path.expanduser(self.destination.path())
        return ExtractOptions(
            archive=archive,
            destination=archive.parent / text,
            entries=entries,
            overwrite=Overwrite(self.overwrite.checkedId()),
            keep_broken=self.keep_broken.isChecked(),
        )


class OverwriteDialog(QDialog):
    """``decision`` stays None when the job is to be cancelled."""

    def __init__(self, conflict: Conflict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Confirm file replace"))
        self.decision: Decision | None = None
        layout = QVBoxLayout(self)

        def details(size: int, mtime_ns: int) -> QLabel:
            return _plain(
                self.tr("{size}, modified {time}").format(
                    size=format_size(size), time=format_time(mtime_ns)
                )
            )

        layout.addWidget(_plain(self.tr("The following file already exists:")))
        layout.addWidget(_plain(escape_text(str(conflict.target))))
        self.existing = details(conflict.existing_size, conflict.existing_mtime_ns)
        layout.addWidget(self.existing)
        layout.addWidget(_plain(self.tr("Would you like to replace it with this one?")))
        self.new = details(conflict.new_size, conflict.new_mtime_ns)
        layout.addWidget(self.new)
        row = QHBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for key, text, action, everything in (
            ("yes", self.tr("&Yes"), Overwrite.REPLACE, False),
            ("yes_all", self.tr("Yes to &All"), Overwrite.REPLACE, True),
            ("rename", self.tr("&Rename"), Overwrite.RENAME, False),
            ("rename_all", self.tr("R&ename All"), Overwrite.RENAME, True),
            ("no", self.tr("&No"), Overwrite.SKIP, False),
            ("no_all", self.tr("No to A&ll"), Overwrite.SKIP, True),
            ("cancel", self.tr("Cancel"), None, False),
        ):
            button = QPushButton(text)
            button.setAutoDefault(key == "no")  # Enter must never destroy anything
            button.setDefault(key == "no")
            decision = None if action is None else Decision(action, everything)
            button.clicked.connect(lambda _=False, d=decision: self._choose(d))
            row.addWidget(button)
            self.buttons[key] = button
        layout.addLayout(row)

    def _choose(self, decision: Decision | None) -> None:
        self.decision = decision
        if decision is None:
            self.reject()
        else:
            self.accept()
