"""The Extract and overwrite dialogs."""

from __future__ import annotations

import os
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from day41.core.formats import stem
from day41.core.operations import (
    Conflict,
    Decision,
    ExtractMode,
    ExtractOptions,
    Overwrite,
    PathMode,
)
from day41.ui.entry_model import escape_text, format_size, format_time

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


def default_name(archive: Path) -> str:
    """The folder name an archive suggests."""
    bare = re.sub(r"(\.part\d+)?\.exe$", "", stem(archive.name), flags=re.IGNORECASE)
    return f"{archive.name}.extracted" if bare in ("", ".", "..", archive.name) else bare


def subfolders(path: str, keep: str = "") -> list[str]:
    """Blocking. Names of the visible folders directly below ``path``, at most
    ``_FOLDER_LIMIT`` of them. ``keep``, the next folder on the way to the destination,
    is always among them when it exists, however crowded the folder is."""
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
    if keep and keep not in names and os.path.isdir(os.path.join(path, keep)):
        names.append(keep)
    return sorted(names, key=str.casefold)


class ExtractDialog(QDialog):
    def __init__(
        self,
        destination: str,
        parent: QWidget | None = None,
        several: bool = False,
        partial: bool = False,
    ) -> None:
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

        self.mode = QButtonGroup(self)
        updates = QGroupBox(self.tr("Update mode"))
        column = QVBoxLayout(updates)
        for text, update in (
            (self.tr("Extract and replace files"), ExtractMode.ALL),
            (self.tr("Extract and &update files"), ExtractMode.UPDATE),
            (self.tr("&Freshen existing files only"), ExtractMode.FRESHEN),
        ):
            button = QRadioButton(text)
            self.mode.addButton(button, update.value)
            column.addWidget(button)
        self.mode.button(ExtractMode.ALL.value).setChecked(True)
        self.subfolders = QCheckBox(self.tr("Extract archives to subfolders"))
        self.subfolders.setVisible(several)

        options = QVBoxLayout()
        options.addWidget(updates)
        options.addWidget(modes)
        options.addWidget(self.keep_broken)
        options.addWidget(self.subfolders)
        options.addWidget(self.show_folder)
        options.addStretch()
        middle = QHBoxLayout()
        middle.addWidget(self.tree, 1)
        middle.addLayout(options)
        general = QWidget()
        page = QVBoxLayout(general)
        page.addWidget(_plain(self.tr("Destination path:")))
        page.addWidget(self.destination)
        page.addLayout(middle, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(general, self.tr("General"))
        self.tabs.addTab(self._advanced(partial), self.tr("Advanced"))
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(_ok_cancel(self))
        self.resize(660, 520)

    def _advanced(self, partial: bool) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.paths = QButtonGroup(self)
        group = QGroupBox(self.tr("File paths"))
        column = QVBoxLayout(group)
        for text, mode in (
            (self.tr("Extract &relative paths"), PathMode.RELATIVE),
            (self.tr("Extract f&ull paths"), PathMode.FULL),
            (self.tr("Do &not extract paths"), PathMode.NONE),
        ):
            button = QRadioButton(text)
            self.paths.addButton(button, mode.value)
            column.addWidget(button)
        self.paths.button(PathMode.RELATIVE.value).setChecked(True)
        layout.addWidget(group)
        self.mtime = QCheckBox(self.tr("Set file &modification time"))
        self.owner = QCheckBox(self.tr("Restore file o&wner and group"))
        self.metadata = QCheckBox(self.tr("Restore Linux &tags and permissions"))
        self.mtime.setChecked(True)
        self.metadata.setChecked(True)
        for box in (self.mtime, self.owner, self.metadata):
            layout.addWidget(box)
        self.delete = QButtonGroup(self)
        group = QGroupBox(self.tr("Delete archive"))
        column = QVBoxLayout(group)
        # The numbers are what ``trash_archive``, ``ask_delete`` and ``options`` read.
        for number, text in (
            (0, self.tr("Keep the archive")),
            (3, self.tr("Ask when everything was extracted")),
            (1, self.tr("Move it to the trash when everything was extracted")),
            (2, self.tr("Delete it permanently when everything was extracted")),
        ):
            button = QRadioButton(text)
            self.delete.addButton(button, number)
            column.addWidget(button)
        self.delete.button(0).setChecked(True)
        why = _plain(
            self.tr(
                "The archive can only be deleted when all of it is extracted: no selection "
                "and no update mode."
            )
        )
        column.addWidget(why)
        layout.addWidget(group)
        layout.addStretch()

        def allowed() -> None:
            whole = not partial and self.mode.checkedId() == ExtractMode.ALL.value
            for number in (1, 2, 3):
                self.delete.button(number).setEnabled(whole)
            if not whole:
                self.delete.button(0).setChecked(True)
            why.setVisible(not whole)

        self.mode.idToggled.connect(lambda *_: allowed())
        allowed()
        return page

    @property
    def trash_archive(self) -> bool:
        return self.delete.checkedId() == 1

    @property
    def ask_delete(self) -> bool:
        return self.delete.checkedId() == 3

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

        keep = ""
        if self._reveal.startswith(path.rstrip("/") + "/"):
            keep = self._reveal[len(path.rstrip("/")) + 1 :].split("/", 1)[0]
        self._background.run(lambda: subfolders(path, keep), loaded)

    def _chosen(self, item: QTreeWidgetItem | None) -> None:
        if item is not None:
            self.destination.set_path(os.fsdecode(bytes(item.data(0, _PATH))))

    def accept(self) -> None:
        if self.destination.path().strip():
            super().accept()

    def options(self, archive: Path, entries: list[str] | None, base: str = "") -> ExtractOptions:
        text = os.path.expanduser(self.destination.path())
        destination = archive.parent / text
        if self.subfolders.isChecked():
            destination /= default_name(archive)
        paths = PathMode(self.paths.checkedId())
        return ExtractOptions(
            archive=archive,
            destination=destination,
            entries=entries,
            overwrite=Overwrite(self.overwrite.checkedId()),
            keep_broken=self.keep_broken.isChecked(),
            mode=ExtractMode(self.mode.checkedId()),
            path_mode=paths,
            base=base if paths is PathMode.RELATIVE else "",
            delete_archive=self.delete.checkedId() == 2,
            restore_mtime=self.mtime.isChecked(),
            restore_owner=self.owner.isChecked(),
            restore_linux_metadata=self.metadata.isChecked(),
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
