"""The Info window: facts about the open archive, or about files and folders on disk."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QLocale, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from day41.core import diskinfo
from day41.core.models import ArchiveListing
from day41.core.tree import ArchiveTree
from day41.ui.entry_model import escape_text, format_size, format_time
from day41.ui.jobs import Background

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

REFRESH_MS = 100


def _plain(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def open_info(window: MainWindow) -> QDialog | None:
    """Open Info for what the window shows. Nothing on disk is touched here."""
    dialog: QDialog
    if window.listing is not None:
        dialog = ArchiveInfoDialog(window.listing, window.tree, window)
    else:
        chosen = [entry.path for entry in window._selected()]
        if chosen:
            dialog = DiskInfoDialog(chosen, window)
        elif window.cwd:
            dialog = DiskInfoDialog([window.cwd], window, contents=True)
        else:
            return None
    dialog.open()
    return dialog


class ArchiveInfoDialog(QDialog):
    def __init__(
        self, listing: ArchiveListing, tree: ArchiveTree, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)

        def yes(value: bool) -> str:
            return self.tr("Yes") if value else self.tr("No")

        ratio = f"{tree.total_packed / tree.total_size:.0%}" if tree.total_size else "-"
        rows = [
            (self.tr("Format"), escape_text(listing.format_name)),
            (self.tr("Files"), str(tree.file_count)),
            (self.tr("Folders"), str(tree.folder_count)),
            (self.tr("Size"), format_size(tree.total_size)),
            (self.tr("Packed size"), format_size(tree.total_packed)),
            (self.tr("Ratio"), ratio),
            (self.tr("Solid"), yes(listing.solid)),
            (self.tr("Locked"), yes(listing.locked)),
            (self.tr("Recovery record"), yes(listing.recovery_record)),
            (self.tr("Encrypted file names"), yes(listing.headers_encrypted)),
            (self.tr("Volume"), yes(listing.volume)),
        ]
        self.setWindowTitle(self.tr("Archive information"))
        form = QFormLayout(self)
        for label, value in rows:
            form.addRow(label + ":", _plain(value))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class DiskInfoDialog(QDialog):
    """Counts in a worker and shows the numbers as they grow."""

    def __init__(
        self, paths: Sequence[str], parent: QWidget | None = None, *, contents: bool = False
    ) -> None:
        super().__init__(parent)
        self.totals = diskinfo.Totals()
        self.result_estimate: diskinfo.Estimate | None = None
        self.background = Background(self)
        # One event for each run, so that stopping one does not reach the next.
        self._cancel = threading.Event()
        self._counting = True
        self._estimating = False
        self._sampled = 0
        self.setWindowTitle(self.tr("Information"))

        layout = QVBoxLayout(self)
        name = QLineEdit(escape_text(paths[0]))
        if len(paths) > 1:
            name.setText(self.tr("{count} selected items").format(count=len(paths)))
        name.setReadOnly(True)
        name.setCursorPosition(0)
        layout.addWidget(name)
        self.status = _plain()
        layout.addWidget(self.status)

        form = QFormLayout()
        self.files, self.folders, self.size_label = _plain(), _plain(), _plain()
        self.on_disk, self.links, self.unreadable = _plain(), _plain(), _plain()
        self.newest = _plain()
        self.largest = QLineEdit()  # a long name scrolls and does not widen the window
        self.largest.setReadOnly(True)
        for title, value in (
            (self.tr("Files"), self.files),
            (self.tr("Folders"), self.folders),
            (self.tr("Size"), self.size_label),
            (self.tr("Size on disk"), self.on_disk),
            (self.tr("Symbolic links"), self.links),
            (self.tr("Unreadable"), self.unreadable),
            (self.tr("Largest file"), self.largest),
            (self.tr("Newest modification"), self.newest),
        ):
            form.addRow(title + ":", value)
        layout.addLayout(form)

        self.types = QTableWidget(0, 3)
        self.types.setHorizontalHeaderLabels([self.tr("Type"), self.tr("Files"), self.tr("Size")])
        self.types.verticalHeader().hide()
        self.types.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.types.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.types)

        self.estimate_label = _plain()
        self.estimate_label.setWordWrap(True)
        layout.addWidget(self.estimate_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.estimate_button = QPushButton(self.tr("&Estimate"))
        self.stop_button = QPushButton(self.tr("&Stop"))
        for button, role in (
            (self.estimate_button, QDialogButtonBox.ButtonRole.ActionRole),
            (self.stop_button, QDialogButtonBox.ButtonRole.ActionRole),
        ):
            button.setAutoDefault(False)
            buttons.addButton(button, role)
        self.estimate_button.setEnabled(False)
        self.estimate_button.clicked.connect(lambda _=False: self.start_estimate())
        self.stop_button.clicked.connect(lambda _=False: self.stop())
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.finished.connect(lambda _: self.stop())
        self.setMinimumWidth(460)

        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()
        self._refresh()
        roots, totals, cancel = list(paths), self.totals, self._cancel
        self.background.run(
            lambda: diskinfo.walk(roots, totals, cancel, contents=contents), self._counted
        )

    @property
    def busy(self) -> bool:
        return self._counting or self._estimating

    def stop(self) -> None:
        self._cancel.set()

    def _refresh(self) -> None:
        totals = self.totals
        self.files.setText(str(totals.files))
        self.folders.setText(str(totals.folders))
        self.size_label.setText(format_size(totals.size))
        self.on_disk.setText(format_size(totals.on_disk))
        self.links.setText(str(totals.links))
        self.unreadable.setText(str(totals.unreadable))
        self.newest.setText(format_time(totals.newest_ns) or "-")
        largest = totals.largest
        text = f"{escape_text(largest[1])} ({format_size(largest[0])})" if largest else "-"
        if self.largest.text() != text:
            self.largest.setText(text)
            self.largest.setCursorPosition(0)
        if self._counting:
            self.status.setText(self.tr("Counting…"))
        if self._estimating:
            size = QLocale().toString(self._sampled / 2**20, "f", 1)
            self.estimate_label.setText(self.tr("Estimating… {size} MiB read").format(size=size))

    def _counted(self, outcome: object) -> None:
        self._counting = False
        self._refresh()
        if isinstance(outcome, Exception):
            self.status.setText(self.tr("Could not count the files."))
        elif self.totals.cancelled:
            self.status.setText(self.tr("Stopped: the numbers are not complete."))
        elif self.totals.limited:
            text = self.tr("Stopped at {count} entries: the numbers are not complete.")
            self.status.setText(text.format(count=self.totals.entries))
        else:
            self.status.clear()
        self._fill_types()
        self._idle()

    def _fill_types(self) -> None:
        rows = self.totals.top_types()
        self.types.setRowCount(len(rows))
        for row, (suffix, files, size) in enumerate(rows):
            name = escape_text(suffix) or self.tr("(no extension)")
            for column, text in enumerate((name, str(files), format_size(size))):
                self.types.setItem(row, column, QTableWidgetItem(text))

    def _idle(self) -> None:
        self.timer.stop()
        self.estimate_button.setEnabled(True)
        self.stop_button.setEnabled(False)

    def start_estimate(self) -> None:
        if self.busy:
            return
        self._estimating, self._sampled = True, 0
        self._cancel = cancel = threading.Event()
        files = list(self.totals.biggest)

        def progress(sampled: int) -> None:
            self._sampled = sampled

        self.estimate_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.timer.start()
        self._refresh()
        self.background.run(lambda: diskinfo.estimate(files, cancel, progress), self._estimated)

    def _estimated(self, outcome: object) -> None:
        self._estimating = False
        self._idle()
        if not isinstance(outcome, diskinfo.Estimate):
            self.estimate_label.setText(self.tr("Could not estimate."))
            return
        self.result_estimate = outcome
        if outcome.cancelled:
            self.estimate_label.setText(self.tr("The estimate was stopped."))
        elif outcome.ratio is None:
            self.estimate_label.setText(self.tr("There is nothing to sample."))
        else:
            text = self.tr(
                "Estimated ratio: {ratio} (sample of {size} MiB, zlib). "
                "RAR's best method usually does better."
            )
            size = QLocale().toString(outcome.sampled / 2**20, "f", 1)
            self.estimate_label.setText(text.format(ratio=f"{outcome.ratio:.0%}", size=size))
