"""WinRAR's archiving dialog: "Archive name and parameters"."""

from __future__ import annotations

import os
import re
import threading
from datetime import datetime
from itertools import chain, count
from pathlib import Path

from PySide6.QtCore import QDate, QDateTime, Qt, QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from day41.core.metadata import MetadataFinding, find_metadata
from day41.core.operations import AfterArchiving, CreateOptions, PathMode, UpdateMode
from day41.core.passwords import MAX_WORDS, MIN_WORDS, WORDS, easy_to_guess, memorable
from day41.core.profiles import ProfileStore
from day41.ui.dialogs import _ok_cancel, _PathEdit, _plain
from day41.ui.entry_model import escape_text, format_size
from day41.ui.jobs import Background
from day41.ui.profiles import Profiles

_KB, _MB, _GB = 1024, 1024**2, 1024**3
DICTIONARIES = [128 * _KB << n for n in range(16)]  # 128 KB to 4 GB
DEFAULT_MASK = "YYYYMMDDHHMMSS"
COMMENT_LIMIT = 256 * _KB
_LIST_LIMIT = 500


def date_text(mask: str, now: datetime) -> str:
    """The common letters of the manual's -ag mask: Y M D H S; M after H is minutes."""
    seen_hour = False

    def part(match: re.Match[str]) -> str:
        nonlocal seen_hour
        run = match[0]
        if run.startswith("{"):
            return run[1:-1]
        letter, length = run[0].upper(), len(run)
        if letter == "Y":
            return f"{now.year:04}"[-length:]
        if letter == "M" and length >= 3 and not seen_hour:
            return now.strftime("%b")
        if letter == "M":
            return f"{now.minute if seen_hour else now.month:0{length}}"
        if letter == "H":
            seen_hour = True
        value = {"D": now.day, "H": now.hour, "S": now.second}[letter]
        return f"{value:0{length}}"

    return re.sub(r"\{[^}]*\}|([YyMmDdHhSs])\1*", part, mask).replace("/", "-")


def read_comment(path: str) -> str:
    with open(path, "rb") as stream:
        return stream.read(COMMENT_LIMIT).decode("utf-8", "replace")


def _masks(text: str) -> list[str]:
    return [m for m in (p.strip() for p in text.split(";")) if m]


def _page(tabs: QTabWidget, title: str) -> QFormLayout:
    page = QWidget()
    tabs.addTab(page, title)
    return QFormLayout(page)


class CommentEdit(QWidget):
    """Plain text only, typed or loaded from a file."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.edit = QPlainTextEdit()
        self.edit.setPlainText(text)
        self.edit.setTabChangesFocus(True)
        self.load_button = QPushButton(self.tr("&Load comment from file…"))
        self.load_button.setAutoDefault(False)
        self.load_button.clicked.connect(self._choose)
        self.error = _plain("")
        self._background = Background(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.error)
        row = QHBoxLayout()
        row.addWidget(self.load_button)
        row.addStretch()
        layout.addLayout(row)

    def _choose(self) -> None:
        dialog = QFileDialog(self, self.tr("Load comment from file"))
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.fileSelected.connect(self.load)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def load(self, path: str) -> None:
        def done(text: object) -> None:
            if isinstance(text, str):
                self.edit.setPlainText(text)
                self.error.clear()
            else:
                self.error.setText(self.tr("The file could not be read."))

        self._background.run(lambda: read_comment(path), done)

    def text(self) -> str:
        return self.edit.toPlainText()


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
        lockable: bool = False,
    ) -> None:
        super().__init__(parent)
        self.sources = sources
        self.folder = folder
        self.existing = existing
        self.now = datetime.now()
        self.cancel_search = threading.Event()
        self._background = Background(self)
        self.setWindowTitle(self.tr("Archive name and parameters"))
        self.tabs = QTabWidget()
        self._general(archive, recovery, lockable)
        self._advanced(volumes)
        self._options()
        self._files()
        self._backup()
        self._time()
        self.comment = CommentEdit()
        self.tabs.addTab(self.comment, self.tr("Comment"))
        self.error = _plain("")
        self.profiles = Profiles(self, ProfileStore())
        self.profile_row.addWidget(self.profiles.button)
        self.profile_row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(self.error)
        layout.addWidget(_ok_cancel(self))
        # Every tab must be seen without scrolling, in every language.
        margins = layout.contentsMargins()
        tabs = self.tabs.tabBar().sizeHint().width() + margins.left() + margins.right() + 8
        self.setMinimumSize(max(560, tabs), 600)
        self.finished.connect(lambda _: self.cancel_search.set())
        self._estimate()
        self._allow_delete()
        self.profiles.apply_default()
        self._preview()
        if sources:
            cancel = self.cancel_search
            self._background.run(lambda: find_metadata(list(sources), cancel), self._found)

    def _general(self, archive: Path, recovery: bool, lockable: bool) -> None:
        form = _page(self.tabs, self.tr("General"))
        self.name = _PathEdit()
        self.name.set_path(str(archive))
        self.name.setReadOnly(self.existing)
        browse = QPushButton(self.tr("&Browse…"))
        browse.setAutoDefault(False)
        browse.setEnabled(not self.existing)
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.name, 1)
        row.addWidget(browse)
        form.addRow(self.tr("Archive name:"), row)
        self.profile_row = QHBoxLayout()
        form.addRow(self.profile_row)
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
        self.level.setCurrentIndex(3)
        form.addRow(self.tr("Compression method:"), self.level)
        self.dictionary = QComboBox()
        self.dictionary.addItem(self.tr("Default"), 0)
        for size in DICTIONARIES:
            unit, suffix = (
                (_GB, "GB") if size >= _GB else (_MB, "MB") if size >= _MB else (_KB, "KB")
            )
            self.dictionary.addItem(f"{size // unit} {suffix}", size // _KB)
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
        self.mode = QComboBox()
        for text, mode in (
            (self.tr("Add and replace files"), UpdateMode.ADD_REPLACE),
            (self.tr("Add and update files"), UpdateMode.ADD_UPDATE),
            (self.tr("Freshen existing files only"), UpdateMode.FRESHEN),
            (self.tr("Skip existing files"), UpdateMode.SKIP_EXISTING),
            (self.tr("Synchronize archive contents"), UpdateMode.SYNCHRONIZE),
        ):
            self.mode.addItem(text, mode.value)
        self.mode.currentIndexChanged.connect(lambda _: self._allow_delete())
        form.addRow(self.tr("Update mode:"), self.mode)
        self.delete = QCheckBox(self.tr("Dele&te files after archiving"))
        self.solid = QCheckBox(self.tr("Create &solid archive"))
        self.recovery = QCheckBox(self.tr("Add &recovery record"))
        self.percent = QSpinBox()
        self.percent.setRange(1, 1000)
        self.percent.setValue(3)
        self.percent.setSuffix(" %")
        self.percent.setEnabled(False)
        self.recovery.toggled.connect(self.percent.setEnabled)
        self.test = QCheckBox(self.tr("T&est archived files"))
        self.lock = QCheckBox(self.tr("Loc&k archive"))
        self.lock.setVisible(lockable)
        form.addRow(self.delete)
        form.addRow(self.solid)
        row = QHBoxLayout()
        row.addWidget(self.recovery)
        row.addWidget(self.percent)
        row.addStretch()
        form.addRow(row)
        self.recovery.setVisible(recovery)
        self.percent.setVisible(recovery)
        form.addRow(self.test)
        form.addRow(self.lock)
        self.metadata = QCheckBox(self.tr("Keep &Linux tags and permissions"))
        self.metadata.setToolTip(
            self.tr(
                "The archive gets one small extra file. Stored attributes can include "
                "the address a file was downloaded from."
            )
        )
        self.found = _plain("")
        self.found.hide()
        form.addRow(self.metadata)
        form.addRow(self.found)
        explanation = _plain(self.metadata.toolTip())
        explanation.setEnabled(False)
        form.addRow(explanation)

    def _advanced(self, volumes: bool) -> None:
        form = _page(self.tabs, self.tr("Advanced"))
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
        self.weak = _plain(
            self.tr(
                "This password may be easy to guess. A longer one, or random words, "
                "protects better."
            )
        )
        self.weak.setWordWrap(True)
        self.weak.hide()
        self.password.textChanged.connect(
            lambda t: self.weak.setVisible(bool(t) and easy_to_guess(t))
        )
        self.make = QPushButton(self.tr("&Make a memorable password"))
        self.make.setAutoDefault(False)
        self.make.clicked.connect(lambda _=False: self._make_password())
        self.words = QSpinBox()
        self.words.setRange(MIN_WORDS, MAX_WORDS)
        self.words.setValue(WORDS)
        self.words.setSuffix(" " + self.tr("words"))
        row = QHBoxLayout()
        row.addWidget(self.make)
        row.addWidget(self.words)
        row.addStretch()
        lost = _plain(
            self.tr("Write the password down: files with a lost password cannot be recovered.")
        )
        lost.setWordWrap(True)
        inner.addRow(self.weak)
        inner.addRow(row)
        inner.addRow(lost)
        inner.addRow(self.show_password)
        inner.addRow(self.encrypt_names)
        form.addRow(group)
        self.recovery_volumes = QSpinBox()
        self.recovery_volumes.setRange(0, 999)
        self.recovery_volumes.setEnabled(False)
        self.volume.textChanged.connect(lambda t: self.recovery_volumes.setEnabled(bool(t.strip())))
        if volumes:
            form.addRow(self.tr("Recovery volumes:"), self.recovery_volumes)
        self.links = QCheckBox(self.tr("Store s&ymbolic links as links"))
        self.links.setChecked(True)
        self.hard_links = QCheckBox(self.tr("Store har&d links as links"))
        self.owner = QCheckBox(self.tr("Save file o&wner and group"))
        for box in (self.links, self.hard_links, self.owner):
            form.addRow(box)
        self.threads = QSpinBox()
        self.threads.setRange(0, 64)
        self.threads.setSpecialValueText(self.tr("Default"))
        form.addRow(self.tr("Threads:"), self.threads)

    def _options(self) -> None:
        form = _page(self.tabs, self.tr("Options"))
        self.delete_mode = QComboBox()
        for text, value in (
            (self.tr("Move to trash"), "trash"),
            (self.tr("Delete files"), "delete"),
            (self.tr("Wipe files"), "wipe"),
        ):
            self.delete_mode.addItem(text, value)
        form.addRow(self.tr("Delete files after archiving:"), self.delete_mode)
        self.delete_why = _plain(
            self.tr(
                "Deleting is off: with excluded or filtered files, another update mode or "
                "no paths, files that are not in the archive could be lost."
            )
        )
        form.addRow(self.delete_why)
        self.quick = QComboBox()
        for text, number in ((self.tr("Default"), 0), (self.tr("All files"), 1)):
            self.quick.addItem(text, number)
        self.quick.addItem(self.tr("None"), 2)
        form.addRow(self.tr("Quick open information:"), self.quick)
        self.blake2 = QCheckBox(self.tr("Use &BLAKE2 file checksum"))
        self.identical = QCheckBox(self.tr("Save &identical files as references"))
        form.addRow(self.blake2)
        form.addRow(self.identical)

    def _files(self) -> None:
        form = _page(self.tabs, self.tr("Files"))
        listed = QListWidget()
        listed.addItems([escape_text(str(p)) for p in self.sources[:_LIST_LIMIT]])
        listed.setMaximumHeight(110)
        form.addRow(self.tr("Files to add:"), listed)
        self.exclude = QLineEdit()
        self.store_only = QLineEdit()
        for edit in (self.exclude, self.store_only):
            edit.setPlaceholderText(self.tr("Masks separated by ;"))
        self.exclude.textChanged.connect(lambda _: self._allow_delete())
        form.addRow(self.tr("Files to exclude:"), self.exclude)
        form.addRow(self.tr("Store without compression:"), self.store_only)
        self.paths = QComboBox()
        for text, mode in (
            (self.tr("Store relative paths"), PathMode.RELATIVE),
            (self.tr("Store full paths"), PathMode.FULL),
            (self.tr("Do not store paths"), PathMode.NONE),
        ):
            self.paths.addItem(text, mode.value)
        self.paths.currentIndexChanged.connect(lambda _: self._allow_delete())
        form.addRow(self.tr("File paths:"), self.paths)
        self.each = QCheckBox(self.tr("&Put each file to separate archive"))
        self.each.setEnabled(not self.existing and bool(self.sources))
        self.each.toggled.connect(lambda _: self._preview())
        form.addRow(self.each)

    def _backup(self) -> None:
        form = _page(self.tabs, self.tr("Backup"))
        self.by_mask = QCheckBox(self.tr("&Generate archive name by mask"))
        self.mask_edit = QLineEdit(DEFAULT_MASK)
        self.preview = _plain("")
        self.by_mask.setEnabled(not self.existing)
        self.mask_edit.setEnabled(False)
        self.by_mask.toggled.connect(self.mask_edit.setEnabled)
        self.by_mask.toggled.connect(lambda _: self._preview())
        self.mask_edit.textChanged.connect(lambda _: self._preview())
        self.name.textChanged.connect(lambda _: self._preview())
        form.addRow(self.by_mask)
        form.addRow(self.tr("Mask:"), self.mask_edit)
        form.addRow(self.preview)
        self.versions = QCheckBox(self.tr("&Keep previous file versions"))
        self.version_count = QSpinBox()
        self.version_count.setRange(0, 9999)
        self.version_count.setSpecialValueText(self.tr("All"))
        self.version_count.setEnabled(False)
        self.versions.toggled.connect(self.version_count.setEnabled)
        form.addRow(self.versions)
        form.addRow(self.tr("Versions to keep:"), self.version_count)

    def _time(self) -> None:
        form = _page(self.tabs, self.tr("Time"))
        self.mtime = QCheckBox(self.tr("Store &modification time"))
        self.mtime.setChecked(True)
        self.ctime = QCheckBox(self.tr("Store &creation time"))
        self.atime = QCheckBox(self.tr("Store last &access time"))
        self.preserve = QCheckBox(self.tr("Pre&serve source files last access time"))
        for box in (self.mtime, self.ctime, self.atime, self.preserve):
            form.addRow(box)
        self.newer = QCheckBox(self.tr("Include files &newer than"))
        self.older = QCheckBox(self.tr("Include files &older than"))
        self.newer_date = QDateEdit(QDate.currentDate())
        self.older_date = QDateEdit(QDate.currentDate())
        for box, edit in ((self.newer, self.newer_date), (self.older, self.older_date)):
            edit.setCalendarPopup(True)
            edit.setEnabled(False)
            box.toggled.connect(edit.setEnabled)
            box.toggled.connect(lambda _: self._allow_delete())
            form.addRow(box, edit)

    def _found(self, finding: object) -> None:
        if self.cancel_search.is_set() or not isinstance(finding, MetadataFinding):
            return
        parts = (
            (finding.attributes, self.tr("{n} with tags or other attributes")),
            (finding.access_lists, self.tr("{n} with extra permissions")),
            (finding.sparse, self.tr("{n} sparse")),
        )
        found = [text.format(n=n) for n, text in parts if n]
        if found:
            self.found.setText(
                self.tr("RAR does not keep everything about these files: {list}.").format(
                    list=", ".join(found)
                )
            )
            self.found.show()

    def _allow_delete(self) -> None:
        if not hasattr(self, "newer"):  # still being built
            return
        safe = not (
            _masks(self.exclude.text()) or self.newer.isChecked() or self.older.isChecked()
        ) and (
            self.mode.currentData() == UpdateMode.ADD_REPLACE.value
            and self.paths.currentData() != PathMode.NONE.value
        )
        self.delete.setEnabled(safe)
        self.delete_mode.setEnabled(safe)
        if not safe:
            self.delete.setChecked(False)
        self.delete.setToolTip("" if safe else self.delete_why.text())
        self.delete_why.setVisible(not safe)

    @property
    def trash_sources(self) -> bool:
        return self.delete.isChecked() and self.delete_mode.currentData() == "trash"

    def _preview(self) -> None:
        if not hasattr(self, "preview"):
            return
        text = ""
        if self.by_mask.isChecked():
            name = self.archive_path().name
            if self.each.isChecked():
                name = self.tr("(each file's name)") + date_text(self.mask_edit.text(), self.now)
            text = self.tr("Resulting name: {name}").format(name=escape_text(name))
        self.preview.setText(text)

    def _make_password(self) -> None:
        """Shown, or nobody could write it down."""
        password = memorable(self.words.value())
        self.password.setText(password)
        self.repeat.setText(password)
        self.show_password.setChecked(True)
        self.password.setCursorPosition(0)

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
            text = self.tr("Memory needed to compress, rough estimate: {size}")
        else:
            text = self.tr("Memory needed to compress, rough estimate: up to {size}")
        self.memory.setText(text.format(size=format_size(7 * size)))

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.tr("Archive name"))
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setOption(QFileDialog.Option.DontConfirmOverwrite)
        dialog.setNameFilters([self.tr("RAR archives (*.rar)")])
        dialog.setDirectory(os.path.dirname(self.name.path()) or self.folder)
        dialog.fileSelected.connect(self.name.set_path)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def _with_date(self, path: Path) -> Path:
        if not self.by_mask.isChecked():
            return path
        return path.with_name(path.name[:-4] + date_text(self.mask_edit.text(), self.now) + ".rar")

    def archive_path(self) -> Path:
        text = os.path.expanduser(self.name.path())
        if not text.lower().endswith(".rar"):
            text += ".rar"
        return self._with_date(Path(self.folder, text))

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
        after = AfterArchiving.KEEP
        if self.delete.isChecked() and self.delete_mode.currentData() != "trash":
            wipe = self.delete_mode.currentData() == "wipe"
            after = AfterArchiving.WIPE if wipe else AfterArchiving.DELETE

        def when(box: QCheckBox, edit: QDateEdit) -> int | None:
            if not box.isChecked():
                return None
            return QDateTime(edit.date(), QTime(0, 0)).toSecsSinceEpoch() * 1_000_000_000

        return CreateOptions(
            archive=self.archive_path(),
            sources=list(self.sources),
            level=self.level.currentData(),
            dictionary_bytes=size or None,
            solid=self.solid.isChecked(),
            volume_bytes=volume_bytes,
            recovery_percent=self.percent.value() if self.recovery.isChecked() else None,
            recovery_volumes=count or None,
            update_mode=UpdateMode(self.mode.currentData()),
            test_after=self.test.isChecked(),
            encrypt_names=password is not None and self.encrypt_names.isChecked(),
            password=password,
            exclude=_masks(self.exclude.text()),
            store_only=_masks(self.store_only.text()),
            path_mode=PathMode(self.paths.currentData()),
            after=after,
            comment=self.comment.text() or None,
            store_mtime=self.mtime.isChecked(),
            store_ctime=self.ctime.isChecked(),
            store_atime=self.atime.isChecked(),
            preserve_atime=self.preserve.isChecked(),
            newer_than_ns=when(self.newer, self.newer_date),
            older_than_ns=when(self.older, self.older_date),
            keep_versions=self.version_count.value() if self.versions.isChecked() else None,
            quick_open=(None, True, False)[self.quick.currentData()],
            blake2=self.blake2.isChecked(),
            identical_as_references=self.identical.isChecked(),
            hard_links=self.hard_links.isChecked(),
            follow_symlinks=not self.links.isChecked(),
            store_owner=self.owner.isChecked(),
            threads=self.threads.value() or None,
            keep_linux_metadata=self.metadata.isChecked(),
        )

    def _separate_name(self, source: Path, folder: Path, taken: set[Path]) -> Path:
        """ "a.txt" gives a.rar, and a.txt.rar if that name is taken."""
        stem = source.name if source.is_dir() else source.stem
        numbered = (f"{source.name}({number})" for number in count(1))
        for name in chain((stem, source.name), numbered):
            path = self._with_date(folder / f"{name}.rar")
            if path not in taken:
                break
        return path

    def all_options(self) -> list[CreateOptions]:
        """One job, or one per source with "separate archive"."""
        first = self.options()
        if not self.each.isChecked():
            return [first]
        jobs = []
        taken = set(self.sources)  # an archive must not be added to itself either
        for source in self.sources:
            job = self.options()
            job.archive = self._separate_name(source, first.archive.parent, taken)
            taken.add(job.archive)
            job.sources = [source]
            jobs.append(job)
        return jobs
