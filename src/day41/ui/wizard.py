"""Tools → Wizard: unpack, create or add in a few steps, as in WinRAR.

The pages only collect; the jobs are the ones of ``ui/flows.py``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWizard,
    QWizardPage,
)

from day41.backends.base import Capability
from day41.core.formats import RAR, ZIP, Choice, Format, by_name, stem
from day41.core.operations import CreateOptions, ExtractOptions, PathMode
from day41.ui.dialogs import _PathEdit, _plain, default_name
from day41.ui.entry_model import escape_text
from day41.ui.flows import suggested_archive, takes_files

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

_START, _ARCHIVE, _DESTINATION, _ADD_TO, _FILES, _NAME, _OPTIONS, _SUMMARY = range(8)
_KB, _MB, _GB = 1024, 1024**2, 1024**3
_LISTED = 500


def show_wizard(window: MainWindow) -> None:
    wizard = Wizard(window)
    wizard.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    wizard.open()


def _button(text: str, clicked: Callable[[], object]) -> QPushButton:
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(lambda _=False: clicked())
    return button


class _Page(QWizardPage):
    def __init__(self, wizard: Wizard, title: str) -> None:
        super().__init__()
        self.wiz = wizard
        self.setTitle(title)
        self.error = _plain("")
        self.column = QVBoxLayout(self)

    def problem(self) -> str:
        return ""

    def validatePage(self) -> bool:
        self.error.setText(self.problem())
        return not self.error.text()

    def initializePage(self) -> None:
        self.error.clear()

    def open_dialog(self, dialog: QFileDialog) -> None:
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()


class StartPage(_Page):
    def __init__(self, wizard: Wizard) -> None:
        super().__init__(wizard, wizard.tr("What do you want to do?"))
        self.unpack_choice = QRadioButton(wizard.tr("Unpack an archive"))
        self.create_choice = QRadioButton(wizard.tr("Create a new archive"))
        self.add_choice = QRadioButton(wizard.tr("Add files to an existing archive"))
        self.unpack_choice.setChecked(True)
        for widget in (self.unpack_choice, self.create_choice, self.add_choice, self.error):
            self.column.addWidget(widget)

    def problem(self) -> str:
        w = self.wiz.w
        if self.unpack_choice.isChecked():
            return ""
        needed = Capability.CREATE if self.create_choice.isChecked() else Capability.UPDATE
        if self.wiz.formats and w._backend.capabilities & needed:
            return ""
        return w.engine_missing_text()

    def nextId(self) -> int:
        if self.unpack_choice.isChecked():
            return _ARCHIVE
        return _FILES if self.create_choice.isChecked() else _ADD_TO


class ArchivePage(_Page):
    """Which archive: to unpack, or to add to."""

    def __init__(self, wizard: Wizard, adding: bool) -> None:
        title = wizard.tr("Choose the archive")
        super().__init__(wizard, title)
        self.adding = adding
        self.archive = _PathEdit()
        self.archive.set_path("")
        row = QHBoxLayout()
        row.addWidget(self.archive, 1)
        row.addWidget(_button(wizard.tr("&Browse…"), self._browse))
        self.column.addLayout(row)
        self.column.addWidget(self.error)

    def _browse(self) -> None:
        from day41.ui.main_window import _PATTERNS  # it imports this module

        dialog = QFileDialog(self, self.title(), self.wiz.w.cwd)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        patterns = f"*{RAR.suffix} *{ZIP.suffix}" if self.adding else _PATTERNS
        filters = [self.wiz.tr("Archives ({patterns})").format(patterns=patterns)]
        if not self.adding:
            filters.append(self.wiz.tr("All files (*)"))
        dialog.setNameFilters(filters)
        dialog.fileSelected.connect(self.archive.set_path)
        self.open_dialog(dialog)

    def path(self) -> Path:
        return Path(self.wiz.w.cwd, os.path.expanduser(self.archive.path()))

    def problem(self) -> str:
        if not self.archive.path():
            return self.wiz.tr("Choose an archive.")
        if self.adding:
            found = by_name(self.path().name)
            if found not in (RAR, ZIP) or found not in self.wiz.formats:
                return self.wiz.tr("Choose a RAR or ZIP archive that Day 41 can add to.")
        return ""

    def nextId(self) -> int:
        return _FILES if self.adding else _DESTINATION


class DestinationPage(_Page):
    def __init__(self, wizard: Wizard) -> None:
        super().__init__(wizard, wizard.tr("Where should the files go?"))
        self._for: Path | None = None
        self.destination = _PathEdit()
        self.destination.set_path("")
        row = QHBoxLayout()
        row.addWidget(self.destination, 1)
        row.addWidget(_button(wizard.tr("&Browse…"), self._browse))
        self.column.addWidget(_plain(wizard.tr("Destination folder:")))
        self.column.addLayout(row)
        self.column.addWidget(self.error)

    def initializePage(self) -> None:
        super().initializePage()
        archive = self.wiz.unpack_page.path()
        if archive != self._for:  # going back and forth keeps what was typed
            self._for = archive
            self.destination.set_path(str(archive.parent / default_name(archive)))

    def _browse(self) -> None:
        archive = self.wiz.unpack_page.path()
        dialog = QFileDialog(self, self.title(), str(archive.parent))
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.fileSelected.connect(self.destination.set_path)
        self.open_dialog(dialog)

    def path(self) -> Path:
        text = os.path.expanduser(self.destination.path())
        return self.wiz.unpack_page.path().parent / text

    def problem(self) -> str:
        return "" if self.destination.path() else self.wiz.tr("Choose a destination folder.")

    def nextId(self) -> int:
        return _SUMMARY


class FilesPage(_Page):
    def __init__(self, wizard: Wizard) -> None:
        super().__init__(wizard, wizard.tr("Which files?"))
        self.found: list[tuple[Path, bool]] = []  # (path, is a folder)
        self.listed = QListWidget()
        row = QHBoxLayout()
        row.addWidget(_button(wizard.tr("Add &files…"), self._choose_files))
        row.addWidget(_button(wizard.tr("Add f&older…"), self._choose_folder))
        row.addWidget(_button(wizard.tr("Clear"), self.clear))
        row.addStretch()
        self.column.addWidget(self.listed)
        self.column.addLayout(row)
        self.column.addWidget(self.error)

    def add(self, names: list[str], folders: bool = False) -> None:
        present = {path for path, _ in self.found}
        for path in map(Path, names):
            if path not in present:
                present.add(path)
                self.found.append((path, folders))
                self.listed.addItem(escape_text(str(path)))

    def clear(self) -> None:
        self.found.clear()
        self.listed.clear()

    def _choose_files(self) -> None:
        dialog = QFileDialog(self, self.wiz.tr("Select files to add"), self.wiz.w.cwd)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.filesSelected.connect(lambda names: self.add(names))
        self.open_dialog(dialog)

    def _choose_folder(self) -> None:
        dialog = QFileDialog(self, self.wiz.tr("Select files to add"), self.wiz.w.cwd)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.filesSelected.connect(lambda names: self.add(names, folders=True))
        self.open_dialog(dialog)

    def sources(self) -> list[Path]:
        return [path for path, _ in self.found]

    def problem(self) -> str:
        return "" if self.found else self.wiz.tr("Choose at least one file or folder.")

    def nextId(self) -> int:
        return _NAME if self.wiz.start.create_choice.isChecked() else _SUMMARY


class NamePage(_Page):
    def __init__(self, wizard: Wizard) -> None:
        super().__init__(wizard, wizard.tr("Name the archive"))
        self._for: list[tuple[Path, bool]] = []
        self.name = _PathEdit()
        self.name.set_path("")
        self.format = QComboBox()
        for found in wizard.formats:
            self.format.addItem(found.name, found.name)
        row = QHBoxLayout()
        row.addWidget(self.name, 1)
        row.addWidget(_button(wizard.tr("&Browse…"), self._browse))
        form = QFormLayout()
        form.addRow(wizard.tr("Archive name:"), row)
        form.addRow(wizard.tr("Archive format:"), self.format)
        self.column.addLayout(form)
        self.column.addWidget(self.error)
        self.format.currentIndexChanged.connect(lambda _: self._format_chosen())
        self.name.textChanged.connect(lambda _: self._name_typed())

    @property
    def chosen(self) -> Format:
        return self.wiz.formats[self.format.currentIndex()]

    def initializePage(self) -> None:
        super().initializePage()
        files = self.wiz.files_page
        if files.found == self._for:
            return
        self._for = list(files.found)
        sources = files.sources()
        target = suggested_archive(files.found, str(sources[0].parent), [self.chosen])
        while target in sources:  # never add an archive to itself
            bare = stem(target.name)
            target = target.with_name(f"{bare}_new{target.name[len(bare) :]}")
        self.name.set_path(str(target))

    def _name_typed(self) -> None:
        asked = by_name(self.name.path())
        if asked in self.wiz.formats and asked != self.chosen:
            self.format.setCurrentIndex(self.wiz.formats.index(asked))

    def _format_chosen(self) -> None:
        path = self.name.path()
        if by_name(path) in (None, self.chosen) or not os.path.basename(path):
            return
        self.name.set_path(stem(path) + self.chosen.suffix)

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.wiz.tr("Archive name"))
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setOption(QFileDialog.Option.DontConfirmOverwrite)
        dialog.setDirectory(os.path.dirname(self.path()))
        dialog.fileSelected.connect(self.name.set_path)
        self.open_dialog(dialog)

    def path(self) -> Path:
        text = os.path.expanduser(self.name.path())
        if by_name(text) != self.chosen:
            text += self.chosen.suffix
        return self.wiz.files_page.sources()[0].parent / text

    def problem(self) -> str:
        if os.path.basename(self.name.path()).lower() in ("", self.chosen.suffix):
            return self.wiz.tr("Enter an archive name.")
        return ""

    def nextId(self) -> int:
        return _OPTIONS


class OptionsPage(_Page):
    """Only the simple choices; the Add window has the rest."""

    def __init__(self, wizard: Wizard) -> None:
        super().__init__(wizard, wizard.tr("Options"))
        self.level = QComboBox()
        names = (
            wizard.tr("Store"),
            wizard.tr("Fastest"),
            wizard.tr("Fast"),
            wizard.tr("Normal"),
            wizard.tr("Good"),
            wizard.tr("Best"),
        )
        for level, text in enumerate(names):
            self.level.addItem(text, level)
        self.level.setCurrentIndex(3)
        self.split = QCheckBox(wizard.tr("&Split into volumes"))
        self.volume_size = QLineEdit()
        self.unit = QComboBox()
        for text, factor in (("B", 1), ("KB", _KB), ("MB", _MB), ("GB", _GB)):
            self.unit.addItem(text, factor)
        self.unit.setCurrentIndex(2)
        self.encrypt = QCheckBox(wizard.tr("&Encrypt with a password"))
        self.password = QLineEdit()
        self.repeat = QLineEdit()
        for edit in (self.password, self.repeat):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        form = QFormLayout()
        form.addRow(wizard.tr("Compression method:"), self.level)
        form.addRow(self.split)
        row = QHBoxLayout()
        row.addWidget(self.volume_size, 1)
        row.addWidget(self.unit)
        form.addRow(wizard.tr("Volume size:"), row)
        form.addRow(self.encrypt)
        form.addRow(wizard.tr("Enter password:"), self.password)
        form.addRow(wizard.tr("Reenter password:"), self.repeat)
        self.column.addLayout(form)
        self.column.addWidget(self.error)
        self.split.toggled.connect(lambda _: self._update_state())
        self.encrypt.toggled.connect(lambda _: self._update_state())

    def initializePage(self) -> None:
        super().initializePage()
        self._update_state()

    def _has(self, choice: Choice) -> bool:
        return bool(self.wiz.name_page.chosen.choices & choice)

    def _update_state(self) -> None:
        self.level.setEnabled(self._has(Choice.LEVEL))
        self.split.setEnabled(self._has(Choice.VOLUMES))
        for widget in (self.volume_size, self.unit):
            widget.setEnabled(self._has(Choice.VOLUMES) and self.split.isChecked())
        self.encrypt.setEnabled(self._has(Choice.PASSWORD))
        for edit in (self.password, self.repeat):
            edit.setEnabled(self._has(Choice.PASSWORD) and self.encrypt.isChecked())

    def volume_bytes(self) -> int | None:
        """None for no volumes. Raises ``ValueError`` on nonsense."""
        if not (self._has(Choice.VOLUMES) and self.split.isChecked()):
            return None
        size = int(
            float(self.volume_size.text().strip().replace(",", ".")) * self.unit.currentData()
        )
        if size <= 0:
            raise ValueError(size)
        return size

    def secret(self) -> str | None:
        if not (self._has(Choice.PASSWORD) and self.encrypt.isChecked()):
            return None
        return self.password.text() or None

    def problem(self) -> str:
        try:
            self.volume_bytes()
        except (ValueError, OverflowError):
            return self.wiz.tr("The volume size is not a valid number.")
        if self._has(Choice.PASSWORD) and self.encrypt.isChecked():
            if not self.password.text():
                return self.wiz.tr("Enter a password.")
            if self.password.text() != self.repeat.text():
                return self.wiz.tr("The passwords do not match.")
        return ""

    def nextId(self) -> int:
        return _SUMMARY


class SummaryPage(_Page):
    def __init__(self, wizard: Wizard) -> None:
        super().__init__(wizard, wizard.tr("Ready"))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.column.addWidget(self.text)

    def initializePage(self) -> None:
        self.text.setPlainText("\n".join(self.wiz.summary()))

    def nextId(self) -> int:
        return -1


class Wizard(QWizard):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.w = window
        self.formats = window._backend.creatable  # RAR first when it is there
        self.setWindowTitle(self.tr("Wizard"))
        self.start = StartPage(self)
        self.unpack_page = ArchivePage(self, adding=False)
        self.destination_page = DestinationPage(self)
        self.add_page = ArchivePage(self, adding=True)
        self.files_page = FilesPage(self)
        self.name_page = NamePage(self)
        self.options_page = OptionsPage(self)
        self.summary_page = SummaryPage(self)
        for number, page in (
            (_START, self.start),
            (_ARCHIVE, self.unpack_page),
            (_DESTINATION, self.destination_page),
            (_ADD_TO, self.add_page),
            (_FILES, self.files_page),
            (_NAME, self.name_page),
            (_OPTIONS, self.options_page),
            (_SUMMARY, self.summary_page),
        ):
            self.setPage(number, page)
        self.resize(560, 420)

    def summary(self) -> list[str]:
        """What Finish will do, with names escaped and no password."""

        def line(label: str, value: object) -> str:
            return f"{label} {escape_text(str(value))}"

        if self.start.unpack_choice.isChecked():
            return [
                line(self.tr("Archive name:"), self.unpack_page.path()),
                line(self.tr("Destination folder:"), self.destination_page.path()),
            ]
        if self.start.add_choice.isChecked():
            lines = [line(self.tr("Archive name:"), self.add_page.path())]
        else:
            options = self.options_page
            lines = [
                line(self.tr("Archive name:"), self.name_page.path()),
                line(self.tr("Archive format:"), self.name_page.chosen.name),
            ]
            if options.level.isEnabled():
                lines.append(line(self.tr("Compression method:"), options.level.currentText()))
            if options.volume_bytes():
                size = f"{options.volume_size.text().strip()} {options.unit.currentText()}"
                lines.append(line(self.tr("Volume size:"), size))
            if options.secret() is not None:
                lines.append(self.tr("The files are encrypted with a password."))
        sources = self.files_page.sources()
        lines += ["", self.tr("Files to add:")]
        lines += [escape_text(str(path)) for path in sources[:_LISTED]]
        if len(sources) > _LISTED:
            lines.append(self.tr("…and {count} more").format(count=len(sources) - _LISTED))
        return lines

    def accept(self) -> None:
        if self.start.unpack_choice.isChecked():
            job = self._unpack
        elif self.start.create_choice.isChecked():
            job = self._create
        else:
            job = self._add
        super().accept()
        job()

    def done(self, result: int) -> None:
        super().done(result)
        if result == QWizard.DialogCode.Rejected:
            self._forget()

    def _forget(self) -> None:
        self.options_page.password.clear()
        self.options_page.repeat.clear()

    def _unpack(self) -> None:
        # The whole archive, asking before a file is replaced.
        job = ExtractOptions(
            self.unpack_page.path(), self.destination_page.path(), path_mode=PathMode.RELATIVE
        )
        self.w.flows._extract([job], show_folder=False, to_trash=False)

    def _create(self) -> None:
        w = self.w
        target, options = self.name_page.path(), self.options_page
        level = options.level.currentData() if options.level.isEnabled() else 3
        job = CreateOptions(
            target,
            self.files_page.sources(),
            level=level,
            volume_bytes=options.volume_bytes(),
            password=options.secret(),
        )
        self._forget()

        def create() -> None:
            w.flows._create([job], lock=False, to_trash=False)

        def looked(exists: object) -> None:
            if exists is True and takes_files(target.name):
                w.flows.confirm_existing(target.name, create)
            elif exists is True:
                w.flows.refuse_existing(target.name)
            elif exists is False:
                create()

        w.background.run(target.exists, looked)

    def _add(self) -> None:
        w = self.w
        archive, sources = self.add_page.path(), self.files_page.sources()
        missing = self.tr("{name} was not found.").format(name=escape_text(archive.name))
        title = self.tr("Problems")

        def looked(there: object) -> None:
            if there is True:
                w.flows._create([CreateOptions(archive, sources)], lock=False, to_trash=False)
            elif there is False:  # creating it is the other path
                w._tell(title, missing)

        w.background.run(archive.is_file, looked)
