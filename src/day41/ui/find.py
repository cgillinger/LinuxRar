"""The Find window: search by name and content, and show the hits in the main window.

Nothing found is ever run or handed to another program from here.
"""

from __future__ import annotations

import os
import stat
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
)

from day41.core import find
from day41.ui.dialogs import _PathEdit, _plain
from day41.ui.entry_model import escape_text, format_size, format_time
from day41.ui.jobs import Background
from day41.ui.viewer import Content, ViewerDialog, read_content

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

DRAIN_MS = 100
_NAME, _FOLDER, _SIZE, _MODIFIED = range(4)
Index = QModelIndex | QPersistentModelIndex


@dataclass(frozen=True)
class Row:
    hit: find.Hit
    name: str
    folder: str  # as shown; for a hit in an archive, the archive and the folder in it
    inner_folder: str = ""


def make_row(hit: find.Hit) -> Row:
    if not hit.inner:
        folder, name = os.path.split(hit.path)
        return Row(hit, name, folder)
    above, _, name = hit.inner.strip("/").rpartition("/")
    return Row(hit, name, f"{hit.path}/{above}" if above else hit.path, above)


class HitModel(QAbstractTableModel):
    def __init__(self, headers: list[str]) -> None:
        super().__init__()
        self._headers = headers
        self.rows: list[Row] = []
        self._column = -1
        self._order = Qt.SortOrder.AscendingOrder

    def clear(self) -> None:
        self.beginResetModel()
        self.rows = []
        self.endResetModel()

    def add(self, rows: list[Row]) -> None:
        first = len(self.rows)
        self.beginInsertRows(QModelIndex(), first, first + len(rows) - 1)
        self.rows += rows
        self.endInsertRows()
        if self._column >= 0:
            self.sort(self._column, self._order)

    def rowCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._headers)

    def headerData(
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._headers[section]
        return None

    def data(self, index: Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.TextAlignmentRole and column == _SIZE:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if column == _NAME:
            return escape_text(row.name)
        if column == _FOLDER:
            return escape_text(row.folder)
        if column == _SIZE:
            return "" if row.hit.is_dir else format_size(row.hit.size)
        return format_time(row.hit.mtime_ns)

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self._column, self._order = column, order
        keys: tuple[Callable[[Row], Any], ...] = (
            lambda r: r.name.casefold(),
            lambda r: r.folder.casefold(),
            lambda r: r.hit.size,
            lambda r: float("-inf") if r.hit.mtime_ns is None else r.hit.mtime_ns,
        )
        if not 0 <= column < len(keys):
            return
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        kept = [(self.rows[i.row()], i.column()) for i in old]
        self.rows.sort(key=keys[column], reverse=order == Qt.SortOrder.DescendingOrder)
        if old:
            places = {id(row): number for number, row in enumerate(self.rows)}
            self.changePersistentIndexList(
                old, [self.index(places[id(row)], col) for row, col in kept]
            )
        self.layoutChanged.emit()


class _HitView(QTableView):
    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Qt would pass Enter on to the dialog, which starts the search over.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.currentIndex().isValid():
                self.activated.emit(self.currentIndex())
        else:
            super().keyPressEvent(event)


@dataclass(eq=False)
class _Run:
    """One search. Its callbacks write here only, so a late one reaches no other."""

    options: find.FindOptions
    cancel: threading.Event = field(default_factory=threading.Event)
    hits: deque[find.Hit] = field(default_factory=deque)
    place: str = ""


class FindDialog(QDialog):
    """Kept and shown again after it is closed; it is never modal."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.w = window
        self.background = Background(self)
        self.run: _Run | None = None
        self.summary: find.FindSummary | None = None
        self.details_dialog: QDialog | None = None
        self.viewer: ViewerDialog | None = None
        self._archive = ""
        self._inside = ""
        self._password: str | None = None
        self.setWindowTitle(self.tr("Find"))

        self.names = QLineEdit()
        self.names.setPlaceholderText(
            self.tr("Masks such as *.txt; a word without * matches part of the name")
        )
        self.text = QLineEdit()
        self.place = _PathEdit()
        self.browse = QPushButton(self.tr("&Browse…"))
        self.browse.clicked.connect(lambda _=False: self._browse())
        where = QHBoxLayout()
        where.addWidget(self.place, 1)
        where.addWidget(self.browse)
        form = QFormLayout()
        form.addRow(self.tr("File names to find:"), self.names)
        form.addRow(self.tr("Text to find:"), self.text)
        form.addRow(self.tr("Where to look:"), where)

        self.match_case = QCheckBox(self.tr("Match case"))
        self.hex = QCheckBox(self.tr("Text is hex"))
        self.hex.toggled.connect(lambda on: self.match_case.setEnabled(not on))
        self.subfolders = QCheckBox(self.tr("Find in subfolders"))
        self.archives = QCheckBox(self.tr("Find in archives"))
        self.hidden = QCheckBox(self.tr("Find in hidden files"))
        self.subfolders.setChecked(True)
        self.archives.setChecked(True)
        boxes = QGridLayout()
        for number, box in enumerate(
            (self.match_case, self.hex, self.subfolders, self.archives, self.hidden)
        ):
            boxes.addWidget(box, number // 3, number % 3)

        self.find_button = QPushButton(self.tr("Find"))
        self.find_button.setDefault(True)
        self.find_button.clicked.connect(lambda _=False: self.start())
        self.stop_button = QPushButton(self.tr("Stop"))
        self.stop_button.clicked.connect(lambda _=False: self.stop())
        self.locate_button = QPushButton(self.tr("Locate"))
        self.locate_button.clicked.connect(lambda _=False: self.locate())
        self.view_button = QPushButton(self.tr("View"))
        self.view_button.clicked.connect(lambda _=False: self.view_hit())
        close = QPushButton(self.tr("Close"))
        close.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.find_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch()
        buttons.addWidget(self.locate_button)
        buttons.addWidget(self.view_button)
        buttons.addWidget(close)
        for button in (
            self.browse,
            self.stop_button,
            self.locate_button,
            self.view_button,
            close,
        ):
            button.setAutoDefault(False)

        self.error = _plain("")
        self.model = HitModel(
            [self.tr("Name"), self.tr("Folder"), self.tr("Size"), self.tr("Modified")]
        )
        self.table = _HitView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        # The end of a path tells which archive it is.
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setTabKeyNavigation(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header = self.table.horizontalHeader()
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        for column, width in enumerate((200, 320, 90)):
            header.resizeSection(column, width)
        header.setStretchLastSection(True)
        self.table.activated.connect(lambda _: self.locate())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_buttons())
        self.model.modelReset.connect(self._update_buttons)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        # A long path must not widen the window.
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.skipped = _plain("")
        self.details_button = QPushButton(self.tr("Details"))
        self.details_button.setAutoDefault(False)
        self.details_button.clicked.connect(lambda _=False: self._details())
        below = QHBoxLayout()
        below.addWidget(self.skipped, 1)
        below.addWidget(self.details_button)
        self.skipped.hide()
        self.details_button.hide()

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(boxes)
        layout.addWidget(self.error)
        layout.addLayout(buttons)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.status)
        layout.addLayout(below)
        self.resize(760, 560)

        self.timer = QTimer(self)
        self.timer.setInterval(DRAIN_MS)
        self.timer.timeout.connect(self._drain)
        self.finished.connect(lambda _: self._closed())
        self._update_buttons()

    def prepare(self) -> None:
        """Before it is shown: start from where the main window is."""
        w = self.w
        self._archive, self._password = w.archive, w._password
        self._inside = w.folder.path if w.in_archive else ""
        self.place.set_path(w.archive or w.cwd)
        self.hidden.setChecked(w.hidden_action.isChecked())
        self.error.clear()
        self.names.setFocus()

    def forget_password(self) -> None:
        self._password = None
        if self.run is not None:  # a hit is opened with what the search had
            self.run.options = replace(self.run.options, password=None)

    def _closed(self) -> None:
        self.stop()
        self._password = None

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.tr("Where to look:"), self.place.path())
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.fileSelected.connect(self.place.set_path)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    # Searching

    def _options(self) -> find.FindOptions | None:
        place = os.path.expanduser(self.place.path())
        if not place.startswith("/"):
            self.error.setText(self.tr("Give the whole path of the place to look in."))
            return None
        same = bool(self._archive) and place == self._archive
        hexed = self.hex.isChecked()
        options = find.FindOptions(
            Path(place),
            names=self.names.text(),
            text="" if hexed else self.text.text(),
            hex=self.text.text() if hexed else "",
            match_case=self.match_case.isChecked(),
            subfolders=self.subfolders.isChecked(),
            archives=self.archives.isChecked(),
            hidden=self.hidden.isChecked(),
            inside=self._inside if same else "",
            password=self._password if same else None,
        )
        try:
            find.check(options)
        except ValueError:
            self.error.setText(
                self.tr("This is not hex: write whole bytes such as 50 4B 03 04.")
                if hexed
                else self.tr("This text cannot be searched for.")
            )
            return None
        return options

    def start(self) -> None:
        options = self._options()
        if options is None:
            return
        self.error.clear()
        if self.run is not None:
            self.run.cancel.set()
        run = self.run = _Run(options, place=str(options.place))
        self.summary = None
        self.model.clear()
        self.skipped.hide()
        self.details_button.hide()
        backend, temp = self.w._backend, self.w.temp

        def search() -> find.FindSummary:
            return find.find(
                options,
                backend,
                temp.new_folder,
                run.hits.append,
                lambda place: setattr(run, "place", place),
                run.cancel,
            )

        self.background.run(search, lambda value: self._done(run, value))
        self.timer.start()
        self._show_searching()
        self._update_buttons()

    def stop(self) -> None:
        if self.run is not None:
            self.run.cancel.set()

    @property
    def searching(self) -> bool:
        return self.timer.isActive()

    def _drain(self) -> None:
        run = self.run
        if run is None:
            return
        found = []
        while run.hits:
            found.append(make_row(run.hits.popleft()))
        if found:
            self.model.add(found)
        if self.summary is None:
            self._show_searching()

    def _show_searching(self) -> None:
        if self.run is None:
            return
        text = self.tr("Searching {place}").format(place=escape_text(self.run.place))
        width = max(self.status.width(), 400)
        self.status.setText(
            self.status.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, width)
        )

    def _done(self, run: _Run, value: object) -> None:
        if run is not self.run:
            return
        self._drain()
        self.timer.stop()
        self._update_buttons()
        if not isinstance(value, find.FindSummary):
            name = type(value).__name__
            self.status.setText(self.tr("The search failed ({error}).").format(error=name))
            return
        self.summary = value
        count = self.model.rowCount()
        text = (
            self.tr("Stopped: {count} found") if value.cancelled else self.tr("{count} found")
        ).format(count=count)
        if value.limited:
            text += ". " + self.tr("Only the first {limit} are shown.").format(limit=find.HIT_LIMIT)
        self.status.setText(text)
        if value.skipped_count:
            self.skipped.setText(
                self.tr("{count} could not be searched").format(count=value.skipped_count)
            )
            self.skipped.show()
            self.details_button.show()

    def skipped_text(self) -> str:
        reasons = {
            find.Skip.UNREADABLE: self.tr("could not be read"),
            find.Skip.PASSWORD: self.tr("needs a password"),
            find.Skip.DAMAGED: self.tr("is damaged, or something in it could not be read"),
            find.Skip.TOO_LARGE: self.tr("is too large to unpack here"),
            find.Skip.PROGRAM_MISSING: self.tr("the program that reads it is missing"),
        }
        skipped = self.summary.skipped if self.summary is not None else []
        return "\n".join(f"{escape_text(name)}: {reasons[why]}" for name, why in skipped)

    def _details(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("Details"))
        text = QPlainTextEdit(self.skipped_text())
        text.setReadOnly(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(text)
        layout.addWidget(buttons)
        dialog.resize(640, 360)
        self.details_dialog = dialog
        dialog.open()

    # A hit

    def current(self) -> Row | None:
        chosen = self.table.selectionModel().selectedRows()
        return self.model.rows[chosen[0].row()] if chosen else None

    def _update_buttons(self) -> None:
        row = self.current()
        self.stop_button.setEnabled(self.searching)
        self.locate_button.setEnabled(row is not None)
        self.view_button.setEnabled(row is not None and not row.hit.inner and not row.hit.is_dir)

    def locate(self) -> None:
        row = self.current() or self._at_cursor()
        if row is None:
            return
        w, hit = self.w, row.hit
        if hit.inner:
            options = self.run.options if self.run is not None else None
            same = options is not None and str(options.place) == hit.path
            password = options.password if options is not None and same else None
            w.open_path(hit.path, inner=row.inner_folder, select=row.name, password=password)
            return
        if row.name.startswith(".") and not w.hidden_action.isChecked():
            w.hidden_action.setChecked(True)  # for now only: the setting stays
        w.open_path(row.folder, select=row.name)

    def _at_cursor(self) -> Row | None:
        index = self.table.currentIndex()
        return self.model.rows[index.row()] if index.isValid() else None

    def view_hit(self) -> None:
        row = self.current()
        if row is None or row.hit.inner or row.hit.is_dir:
            return
        path = Path(row.hit.path)

        def read() -> Content:
            if not stat.S_ISREG(os.lstat(path).st_mode):
                raise OSError("not a regular file")
            return read_content(path)

        def loaded(content: object) -> None:
            if not isinstance(content, Content):
                self.w._tell(self.w.tr("View"), self.w.tr("The file could not be read."))
                return
            self.viewer = ViewerDialog(row.name, content, self)
            self.viewer.open()

        self.background.run(read, loaded)
