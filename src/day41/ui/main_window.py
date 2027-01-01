"""Main window: browse disk folders and archives in one list, as in WinRAR."""

from __future__ import annotations

import gc
import os
import re
import stat
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote_from_bytes

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QDrag,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from day41 import __version__
from day41.backends.base import ArchiveBackend, Capability
from day41.core import volumes
from day41.core.disk import DiskEntry, list_folder
from day41.core.encodings import NAME_ENCODINGS
from day41.core.formats import RAR, is_document
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    JobControl,
    ProgressCallback,
    ReconstructReport,
    RepairOptions,
    RepairReport,
    Report,
    VolumeRepairReport,
)
from day41.core.settings import SettingsStore
from day41.core.tree import ArchiveTree, Folder, Node
from day41.license.api import EVALUATION_DAYS, LicenseService, LicenseState
from day41.ui import attention, sfx
from day41.ui import help as help_topics
from day41.ui import report as reports
from day41.ui.add_dialog import AddDialog
from day41.ui.benchmark import Benchmarker
from day41.ui.clipboard import Clipboard, file_data
from day41.ui.convert import Converter
from day41.ui.dialogs import ExtractDialog, default_name
from day41.ui.editing import Editing
from day41.ui.engine_setup import EngineDialog, Installer
from day41.ui.entry_model import (
    EXACT_WIDTH,
    NAME,
    PACKED,
    SIZE,
    ColumnChoice,
    EntryModel,
    Index,
    escape_text,
    format_size,
    theme_icon,
)
from day41.ui.favorites import Favorites
from day41.ui.find import FindDialog
from day41.ui.flows import Flows, one_per_set
from day41.ui.jobs import Background, JobController, Outcome, ProgressWindow, Task
from day41.ui.messages import PASSWORD_KINDS, error_text, plain_warnings
from day41.ui.navigation import Navigation
from day41.ui.power import run_power
from day41.ui.queue import QUEUEABLE, CountdownDialog, Pending, QueuePanel, when_done_box
from day41.ui.recovery import (
    ARCHIVE_NAME,
    VOLUME_NAME,
    ProtectDialog,
    ReconstructResultDialog,
    RepairDialog,
    RepairResultDialog,
    VolumeRepairResultDialog,
)
from day41.ui.scan import scan_archives
from day41.ui.selection import Selector
from day41.ui.session_password import SessionPassword
from day41.ui.settings import SettingsDialog
from day41.ui.tempstore import TempStore
from day41.ui.viewer import printable
from day41.ui.wizard import show_wizard

APP_NAME = "Day 41"
LIST_COLUMN_LIMIT = 400  # pixels; longer names are elided
SEARCH_DELAY_MS = 200
_MAX_WARNINGS_SHOWN = 5
_DAMAGE = (
    ErrorKind.BAD_ARCHIVE,
    ErrorKind.CHECKSUM,
    ErrorKind.FATAL,
    ErrorKind.READ,
    ErrorKind.WARNING,
)
QUIT_WAIT_MS = 5000

Lister = Callable[[str], list[DiskEntry]]
Opener = Callable[[DiskEntry], None]


def app_icon() -> QIcon:
    """Empty if this Qt cannot render SVG."""
    data = resources.files("day41").joinpath("resources/day41.svg").read_bytes()
    pixmap = QPixmap()
    pixmap.loadFromData(data)
    return QIcon() if pixmap.isNull() else QIcon(pixmap)


def toolbar_icon(name: str, theme: str, fallback: QStyle.StandardPixmap) -> QIcon:
    """Our own drawing, or the theme's icon if it is missing or cannot be rendered."""
    pixmap = QPixmap()
    try:
        source = resources.files("day41").joinpath(f"resources/icons/{name}.svg")
        pixmap.loadFromData(source.read_bytes())
    except OSError:
        pass
    return theme_icon(theme, fallback) if pixmap.isNull() else QIcon(pixmap)


def default_destination(archive: Path) -> Path:
    """A folder named after the archive, beside it."""
    return archive.parent / default_name(archive)


def stored_paths(nodes: list[Node]) -> list[str]:
    """What the listing stored for these rows; a stored folder covers its contents."""
    paths: list[str] = []
    stack = list(reversed(nodes))
    while stack:
        node = stack.pop()
        if node.entry is not None:
            paths.append(node.entry.path)
        elif isinstance(node, Folder):  # never stored itself: take what is below
            stack.extend(reversed(node.children))
    return paths


def open_with_desktop(entry: DiskEntry) -> None:
    """Only for files on disk, never for anything inside an archive."""
    # Encoded from bytes so that names which are not UTF-8 survive.
    url = b"file://" + quote_from_bytes(os.fsencode(entry.path)).encode()
    QDesktopServices.openUrl(QUrl.fromEncoded(url))


_gc_lock = threading.Lock()
_gc_depth = 0
_gc_restore = False


@contextmanager
def gc_paused() -> Iterator[None]:
    """No cyclic collection while any job is parsing; it would hold the GIL."""
    global _gc_depth, _gc_restore
    with _gc_lock:
        if _gc_depth == 0:
            _gc_restore = gc.isenabled()
            gc.disable()
        _gc_depth += 1
    try:
        yield
    finally:
        with _gc_lock:
            _gc_depth -= 1
            if _gc_depth == 0 and _gc_restore:
                gc.enable()


# How the code pages are written for the user, where it differs from iconv.
_WINDOWS_NAMES = {"CP1250": "Windows-1250", "CP1251": "Windows-1251", "CP1252": "Windows-1252"}
_WINDOWS_NAMES |= {"SHIFT_JIS": "Shift_JIS", "BIG5": "Big5"}


@dataclass
class _Request:
    path: str
    generation: int
    inner: str = ""
    password: str | None = field(default=None, repr=False)
    activated: DiskEntry | None = None  # set when a file in the list was opened
    history: str = "push"
    select: str = ""
    name_encoding: str = ""


@dataclass
class _Result:
    request: _Request
    entries: list[DiskEntry] | None = None
    listing: ArchiveListing | None = None
    tree: ArchiveTree | None = None
    other_file: bool = False
    error: ArchiveError | None = None
    os_error: str = ""
    redirected: bool = False  # a later volume was asked for, the first one is shown
    missing: str = ""  # the volume that is not there
    password: str | None = field(default=None, repr=False)  # opened the listing


class _Signals(QObject):
    done = Signal(object)


def _find_file(path: str) -> tuple[str, str]:
    """Split "/dir/a.rar/inner" into the file on disk and the path inside it."""
    parts = path.split("/")
    for end in range(2, len(parts)):
        head = "/".join(parts[:end])
        if stat.S_ISREG(os.stat(head).st_mode):
            return head, "/".join(parts[end:])
    raise FileNotFoundError(2, os.strerror(2))


def _list_set(
    backend: ArchiveBackend, path: Path, password: str | None, encoding: str = ""
) -> tuple[Path, ArchiveListing, str]:
    """List ``path``, from the first volume of its set if that is there. Also the
    name of a volume that is lacking, or ""."""
    start = volumes.first(path)

    def read(found: Path) -> ArchiveListing:
        if encoding:
            return backend.list_archive(found, password, name_encoding=encoding)
        return backend.list_archive(found, password)

    listing = None
    if start != path:
        try:
            listing = read(start)
        except ArchiveError as error:
            if error.kind in PASSWORD_KINDS:
                raise
    if listing is None:
        start, listing = path, read(path)
    reported = any("volume is missing" in w for w in listing.warnings)
    missing = volumes.missing_for(start, reported) if listing.volume else ""
    return start, listing, missing


def _run_job(backend: ArchiveBackend, lister: Lister, request: _Request, signals: _Signals) -> None:
    result = _Result(request)
    password, request.password = request.password, None
    try:
        try:
            mode = os.stat(request.path).st_mode
        except NotADirectoryError:
            request.path, request.inner = _find_file(request.path)
            mode = os.stat(request.path).st_mode
        if stat.S_ISDIR(mode):
            request.path = os.path.normpath(request.path)
            result.entries = lister(request.path)
        elif request.activated is not None and is_document(request.activated.name):
            result.other_file = True  # a .docx is a ZIP, but it is its program's to open
        elif stat.S_ISREG(mode) and backend.can_open(Path(request.path)):
            with gc_paused():
                start, result.listing, result.missing = _list_set(
                    backend, Path(request.path), password, request.name_encoding
                )
                result.redirected = start != Path(request.path)
                request.path = str(start)
                result.tree = ArchiveTree(result.listing.entries)
            result.password = password
        else:
            result.other_file = True
    except ArchiveError as error:
        result.error = error
    except OSError as error:
        result.os_error = error.strerror or type(error).__name__
    except Exception as error:  # a worker must always answer
        # Only the type: the message could quote the arguments.
        result.error = ArchiveError(ErrorKind.UNKNOWN, type(error).__name__)
    finally:
        password = None
    try:
        signals.done.emit(result)
    except RuntimeError:  # application is shutting down
        pass


# For the file dialog. The compressed tars are covered by their last suffix.
_PATTERNS = " ".join(
    f"*.{suffix}"
    for suffix in (
        "rar zip 7z 001 tar gz tgz bz2 tbz2 tbz xz txz zst tzst lz4 lzma tlz lz z taz "
        "cab arj lzh lha cpio deb rpm iso xar jar cbz cbr"
    ).split()
)

BUY_URL = "https://www.win-rar.com/"


class PasswordDialog(QDialog):
    def __init__(self, archive_name: str, wrong: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Password required"))
        text = (
            self.tr("Wrong password. Try again for {name}:")
            if wrong
            else self.tr("Enter the password for {name}:")
        )
        label = QLabel(text.format(name=escape_text(archive_name)))
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_button = QPushButton(self.tr("&Show"))
        self.show_button.setCheckable(True)
        self.show_button.setAutoDefault(False)
        self.show_button.toggled.connect(self._toggle)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.edit)
        row.addWidget(self.show_button)
        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addLayout(row)
        layout.addWidget(buttons)

    def _toggle(self, shown: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        self.edit.setEchoMode(mode)
        self.show_button.setText(self.tr("&Hide") if shown else self.tr("&Show"))

    def take_password(self) -> str:
        """Return the password and clear the field."""
        password = self.edit.text()
        self.edit.clear()
        return password


# For the type checker only: the mixin is mixed into item views.
if TYPE_CHECKING:
    _KeysBase = QAbstractItemView
else:
    _KeysBase = object


class _EntryKeys(_KeysBase):
    """The keys and the marking that the table and the list share."""

    up_requested: Signal  # declared by each view class
    drag_requested: Signal
    keypad_pressed: Signal

    def startDrag(self, actions: Qt.DropAction) -> None:
        self.drag_requested.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        # The same characters from the main keyboard go to type-ahead.
        keypad = bool(event.modifiers() & Qt.KeyboardModifier.KeypadModifier)
        if keypad and key in (Qt.Key.Key_Plus, Qt.Key.Key_Minus, Qt.Key.Key_Asterisk):
            self.keypad_pressed.emit(key)
        elif key == Qt.Key.Key_Backspace or (control and key == Qt.Key.Key_PageUp):
            self.up_requested.emit()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) or (
            control and key == Qt.Key.Key_PageDown
        ):
            if self.currentIndex().isValid():
                self.activated.emit(self.currentIndex())
        elif key in (Qt.Key.Key_Space, Qt.Key.Key_Insert):
            self._mark()
        else:
            super().keyPressEvent(event)

    def _offset(self) -> int:
        model = self.model()
        return model.offset if isinstance(model, EntryModel) else 0

    def _mark(self) -> None:
        """Toggle the mark on the current row and move down."""
        index = self.currentIndex()
        if not index.isValid():
            return
        flags = QItemSelectionModel.SelectionFlag
        if index.row() >= self._offset():
            self.selectionModel().select(index, flags.Toggle | flags.Rows)
        below = self.model().index(index.row() + 1, 0)
        if below.isValid():
            self.selectionModel().setCurrentIndex(below, flags.NoUpdate)

    def selectAll(self) -> None:
        """Everything except the ".." row."""
        model = self.model()
        if model.rowCount() > self._offset():
            everything = QItemSelection(
                model.index(self._offset(), 0),
                model.index(model.rowCount() - 1, model.columnCount() - 1),
            )
            self.selectionModel().select(
                everything, QItemSelectionModel.SelectionFlag.ClearAndSelect
            )


class _EntryView(_EntryKeys, QTableView):
    up_requested = Signal()
    drag_requested = Signal()
    keypad_pressed = Signal(int)  # the numpad's +, - or *


class _NameDelegate(QStyledItemDelegate):
    """Every name in the list gets the same room, set by the list."""

    width = 0

    def sizeHint(self, option: QStyleOptionViewItem, index: Index) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(self.width or size.width(), size.height())


class _EntryList(_EntryKeys, QListView):
    """Names only, flowing down and then to the right (WinRAR's "List")."""

    up_requested = Signal()
    drag_requested = Signal()
    keypad_pressed = Signal(int)

    def __init__(self, model: EntryModel, selection: QItemSelectionModel) -> None:
        super().__init__()
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.TopToBottom)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)  # keeps the extension and "*"
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setDragEnabled(True)
        self._delegate = _NameDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setModel(model)
        self.setModelColumn(NAME)
        self.setSelectionModel(selection)

    def reset(self) -> None:
        self._delegate.width = 0  # other names: measure again
        super().reset()

    def doItemsLayout(self) -> None:
        # Uniform sizes are taken from one row, whichever it is, so all get one width.
        if not self._delegate.width:  # not at every resize: that is slow with many rows
            self._delegate.width = self._column_width()
        super().doItemsLayout()

    def _column_width(self) -> int:
        model = self.model()
        metrics = self.fontMetrics()
        widest = max(
            (
                metrics.horizontalAdvance(model.index(row, NAME).data())
                for row in range(model.rowCount())
            ),
            default=0,
        )
        if not model.rowCount():
            return 0
        # The icon and margins; one very long name must not make every column huge.
        return min(widest + self.iconSize().width() + 40, LIST_COLUMN_LIMIT)


class MainWindow(QMainWindow):
    listing_finished = Signal()

    def __init__(
        self,
        backend: ArchiveBackend,
        start_folder: str | None = None,
        lister: Lister = list_folder,
        opener: Opener = open_with_desktop,
        license_service: LicenseService | None = None,
        temp_root: Path | None = None,
        power: Callable[[str], None] | None = None,
        installer: Installer | None = None,
    ) -> None:
        super().__init__()
        self._backend = backend
        self._lister = lister
        self._opener = opener
        self._generation = 0
        self._threads: list[threading.Thread] = []
        self.status_after = ""  # said when the folder has been listed again
        # Disk state. ``cwd`` is empty until a folder has been read.
        self.cwd = ""
        self._disk: list[DiskEntry] = []
        # Archive state. ``archive`` is empty in file management mode.
        self.archive = ""
        self.listing: ArchiveListing | None = None
        self.tree = ArchiveTree()
        self.folder: Folder = self.tree.root
        # Disk paths or archive folders; cleared when the mode changes.
        self._back: list[str | Folder] = []
        self._forward: list[str | Folder] = []
        self.password_dialog: PasswordDialog | None = None
        self.info_dialog: QDialog | None = None
        self.find_dialog: FindDialog | None = None
        self.settings_dialog: SettingsDialog | None = None
        self.about_dialog: QDialog | None = None
        self.add_dialog: AddDialog | None = None
        self.extract_dialog: ExtractDialog | None = None
        self.repair_dialog: RepairDialog | None = None
        self.protect_dialog: ProtectDialog | None = None
        self.result_dialog: QDialog | None = None
        self._repair_target: Path | None = None
        self.message: QMessageBox | None = None
        self.context_menu: QMenu | None = None
        self.file_dialog: QFileDialog | None = None
        self.session = SessionPassword(self)  # the password of the open archive
        self._job_targets: list[Path | None] = []
        self._show_when_done: Path | None = None
        self._quitting = False
        self._license = license_service
        self.installer = installer
        self.engine_dialog: EngineDialog | None = None
        self.license_state: LicenseState | None = None
        self.background = Background(self)
        self.jobs = JobController(self._ask_job_password, self)
        self.jobs.finished.connect(self._job_finished)
        self.flows = Flows(self)
        self.clipboard = Clipboard(self)
        self._then: Callable[[Outcome], None] | None = None
        self.queue = QueuePanel()
        self._power = power
        self._run_began: float | None = None  # first job of a queue
        self.when_done = ""
        self._all_ok = True  # since the queue was last empty
        self.countdown: CountdownDialog | None = None
        self.jobs.window_opened = self._add_when_done
        self.temp = TempStore(temp_root)
        self.editing = Editing(self, self.temp)
        self._signals = _Signals()
        self._signals.done.connect(self._on_done, Qt.ConnectionType.QueuedConnection)

        values = SettingsStore().load()
        self.model = EntryModel(self)
        self.view = _EntryView()
        self.view.setModel(self.model)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(NAME, Qt.SortOrder.AscendingOrder)
        self.view.setShowGrid(False)
        self.view.setWordWrap(False)
        self.view.setTabKeyNavigation(False)
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.columns = ColumnChoice(self.view, self.model)
        self.columns.save_failed.connect(self._settings_not_saved)
        if values["exact_sizes"]:
            self.set_exact_sizes(True)
        self.view.activated.connect(self._activate)
        self.view.up_requested.connect(self.go_up)
        self.view.setDragEnabled(True)
        self.view.drag_requested.connect(self._drag_out)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_selection())
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)

        self.list_view = _EntryList(self.model, self.view.selectionModel())
        self.list_view.activated.connect(self._activate)
        self.list_view.up_requested.connect(self.go_up)
        self.list_view.drag_requested.connect(self._drag_out)
        self.list_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._context_menu)
        self.views = QStackedWidget()
        self.views.addWidget(self.view)
        self.views.addWidget(self.list_view)

        self.navigation = Navigation(self)
        self._make_actions()
        self.hidden_action.setChecked(bool(values["show_hidden"]))

        up_button = QToolButton()
        up_button.setDefaultAction(self.up_action)
        up_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.address = QLineEdit()
        self.address.returnPressed.connect(self._address_entered)
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Find in archive"))
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(260)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DELAY_MS)
        self._search_timer.timeout.connect(self.run_search)
        self.search.textChanged.connect(lambda _: self._search_timer.start())

        self.notice = QFrame()
        self.notice.setFrameShape(QFrame.Shape.StyledPanel)
        self.notice_label = QLabel()
        self.notice_label.setTextFormat(Qt.TextFormat.PlainText)
        self.notice_label.setWordWrap(True)
        close = QPushButton(self.tr("Dismiss"))
        close.clicked.connect(self.notice.hide)
        self.details_button = QPushButton(self.tr("Details"))
        self.details_button.setCheckable(True)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(100)
        self.details_button.toggled.connect(self.details.setVisible)
        notice_row = QHBoxLayout()
        notice_row.addWidget(self.notice_label, 1)
        self.repair_button = QPushButton(self.tr("Repair…"))
        self.repair_button.clicked.connect(lambda _=False: self._repair_offered())
        self.repair_button.hide()
        notice_row.addWidget(self.repair_button)
        self.engine_button = QPushButton(self.tr("Get RAR…"))
        self.engine_button.clicked.connect(lambda _=False: self.offer_engine())
        self.engine_button.hide()
        notice_row.addWidget(self.engine_button)
        notice_row.addWidget(self.details_button)
        notice_row.addWidget(close)
        notice_layout = QVBoxLayout(self.notice)
        notice_layout.addLayout(notice_row)
        notice_layout.addWidget(self.details)
        self.notice.hide()

        address_row = QHBoxLayout()
        address_row.addWidget(up_button)
        address_row.addWidget(self.address, 1)
        address_row.addWidget(self.search)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(address_row)
        layout.addWidget(self.notice)
        self.comment_pane = QPlainTextEdit()
        self.comment_pane.setReadOnly(True)
        self.comment_pane.hide()
        splitter = QSplitter()
        splitter.addWidget(self.views)
        splitter.addWidget(self.comment_pane)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        self.navigation.attach(splitter)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.queue)
        self.setCentralWidget(central)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.totals = QLabel()
        self.totals.setTextFormat(Qt.TextFormat.PlainText)
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.totals)
        self.encoding_label = QLabel()
        self.encoding_label.setTextFormat(Qt.TextFormat.PlainText)
        self.encoding_label.hide()
        self.statusBar().addPermanentWidget(self.encoding_label)
        self.statusBar().addPermanentWidget(self.session.key)
        self.job_button = QPushButton()
        self.job_button.setFlat(True)
        self.job_button.hide()
        self.job_button.clicked.connect(lambda _=False: self.jobs.to_foreground())
        self.statusBar().addPermanentWidget(self.job_button)
        self.jobs.status_changed.connect(self._job_status)
        self.setAcceptDrops(True)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1000, 640)
        self._apply_mode()
        if start_folder is not None:
            self.open_path(start_folder)
        self.refresh_license()

    @property
    def in_archive(self) -> bool:
        return bool(self.archive)

    @property
    def _password(self) -> str | None:
        return self.session.value

    @_password.setter
    def _password(self, value: str | None) -> None:
        self.session.set(value)

    def _action(
        self,
        text: str,
        icon: str,
        fallback: QStyle.StandardPixmap,
        slot: Callable[[], object],
        *shortcuts: str,
    ) -> QAction:
        action = QAction(theme_icon(icon, fallback), text, self)
        action.setShortcuts([QKeySequence(s) for s in shortcuts])
        action.triggered.connect(lambda _=False: slot())
        return action

    def _make_actions(self) -> None:
        sp = QStyle.StandardPixmap
        add = self._action
        self.open_action = add(
            self.tr("&Open archive…"),
            "document-open",
            sp.SP_DialogOpenButton,
            self._choose_archive,
            "Ctrl+O",
        )
        self.select_all_action = add(
            self.tr("&Select all"),
            "edit-select-all",
            sp.SP_DialogApplyButton,
            lambda: self.view.selectAll(),
            "Ctrl+A",
        )
        # Only while the list has focus: the text fields keep their own Ctrl+A.
        self.select_all_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.view.addAction(self.select_all_action)
        quit_action = add(
            self.tr("E&xit"), "application-exit", sp.SP_DialogCloseButton, self.close, "Ctrl+W"
        )
        self.back_action = add(
            self.tr("&Back"), "go-previous", sp.SP_ArrowBack, self.go_back, "Alt+Left"
        )
        self.forward_action = add(
            self.tr("For&ward"), "go-next", sp.SP_ArrowForward, self.go_forward, "Alt+Right"
        )
        self.up_action = add(self.tr("&Up"), "go-up", sp.SP_ArrowUp, self.go_up, "Alt+Up")
        self.find_action = add(
            self.tr("Find"),
            "edit-find",
            sp.SP_FileDialogContentsView,
            self.show_find,
            "F3",
        )
        self.convert_action = add(
            self.tr("Con&vert archives…"),
            "document-save-as",
            sp.SP_FileDialogNewFolder,
            Converter(self).ask,
            "Alt+Q",
        )
        self.scan_action = add(
            self.tr("Scan archive for &viruses…"),
            "security-medium",
            sp.SP_MessageBoxWarning,
            lambda: scan_archives(self),
        )
        self.benchmark_action = add(
            self.tr("&Benchmark…"),
            "speedometer",
            sp.SP_ComputerIcon,
            Benchmarker(self).open,
            "Alt+B",
        )
        self.info_action = add(
            self.tr("Info"),
            "dialog-information",
            sp.SP_MessageBoxInformation,
            self.show_info,
            "Alt+I",
        )
        self.wizard_action = add(
            self.tr("Wizard"),
            "tools-wizard",
            sp.SP_FileDialogStart,
            lambda: show_wizard(self),
        )
        self.wizard_action.setIcon(toolbar_icon("wizard", "tools-wizard", sp.SP_FileDialogStart))
        self.add_action = add(
            self.tr("Add files to archive"), "list-add", sp.SP_FileIcon, self.add_files, "Alt+A"
        )
        self.extract_action = add(
            self.tr("Extract to a specified folder"),
            "archive-extract",
            sp.SP_DirOpenIcon,
            self.extract_to,
            "Alt+E",
        )
        self.extract_now_action = add(
            self.tr("Extract without confirmation"),
            "archive-extract",
            sp.SP_DirOpenIcon,
            self.extract_now,
            "Alt+W",
        )
        self.test_action = add(
            self.tr("Test archived files"),
            "dialog-ok-apply",
            sp.SP_DialogApplyButton,
            self.test_files,
            "Alt+T",
        )
        self.repair_action = add(
            self.tr("Repair archive"),
            "tools-wizard",
            sp.SP_BrowserReload,
            self.repair_archive,
            "Alt+R",
        )
        self.protect_action = add(
            self.tr("Protect archive from damage"),
            "security-high",
            sp.SP_DialogSaveButton,
            self.protect_archive,
            "Alt+P",
        )
        self.reconstruct_action = add(
            self.tr("Reconstruct missing volumes"),
            "view-refresh",
            sp.SP_BrowserReload,
            self.reconstruct_volumes,
        )
        self.sfx_action = sfx.action(self)
        self.view_action = add(
            self.tr("View file"),
            "document-preview",
            sp.SP_FileDialogContentsView,
            self.editing.view,
            "Alt+V",
        )
        self.delete_action = add(
            self.tr("Delete files"), "edit-delete", sp.SP_TrashIcon, self.editing.delete, "Del"
        )
        self.rename_action = add(
            self.tr("Rename file"), "edit-rename", sp.SP_FileIcon, self.editing.rename, "F2"
        )
        # A key only, as in WinRAR: no menu entry.
        self.remove_action = QAction(self.tr("Delete permanently"), self)
        self.remove_action.setShortcut(QKeySequence("Shift+Del"))
        self.remove_action.triggered.connect(lambda _=False: self.editing.delete_permanently())
        # Only while the list has focus: text fields keep their own Del.
        for action in (self.delete_action, self.rename_action, self.remove_action):
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            self.view.addAction(action)
        self.comment_action = add(
            self.tr("Add archive comment"),
            "insert-text",
            sp.SP_FileDialogDetailedView,
            self.editing.comment,
            "Alt+M",
        )
        self.lock_action = add(
            self.tr("Lock archive"),
            "object-locked",
            sp.SP_MessageBoxWarning,
            self.editing.lock,
            "Alt+L",
        )
        self.copy_action = QAction(self.tr("Save archive copy as…"), self)
        self.copy_action.triggered.connect(lambda _=False: self.editing.save_copy())
        self.password_action = add(
            self.tr("Session &password…"),
            "dialog-password",
            sp.SP_DialogOkButton,
            self.session.ask,
            "Ctrl+P",
        )
        self.report_action = add(
            self.tr("Generate &report…"),
            "x-office-document",
            sp.SP_FileDialogDetailedView,
            lambda: reports.show_report(self),
            "Alt+G",
        )
        # Our own key: none of WinRAR's for printing is confirmed.
        self.print_action = add(
            self.tr("Pr&int…"),
            "document-print",
            sp.SP_FileIcon,
            lambda: reports.print_list(self),
            "Ctrl+Alt+P",
        )
        self.edit_actions = [
            self.view_action,
            self.delete_action,
            self.rename_action,
            self.comment_action,
            self.lock_action,
        ]
        for action, short, icon, theme, fallback in (
            (self.view_action, self.tr("View"), "view", "document-preview", sp.SP_FileIcon),
            (self.delete_action, self.tr("Delete"), "delete", "edit-delete", sp.SP_TrashIcon),
            (self.repair_action, self.tr("Repair"), "repair", "tools-wizard", sp.SP_BrowserReload),
            (self.add_action, self.tr("Add"), "add", "list-add", sp.SP_FileIcon),
            (
                self.extract_action,
                self.tr("Extract To"),
                "extract",
                "archive-extract",
                sp.SP_DirOpenIcon,
            ),
            (self.test_action, self.tr("Test"), "test", "dialog-ok-apply", sp.SP_DialogApplyButton),
            (self.find_action, self.tr("Find"), "find", "edit-find", sp.SP_FileDialogContentsView),
            (
                self.info_action,
                self.tr("Info"),
                "info",
                "dialog-information",
                sp.SP_MessageBoxInformation,
            ),
        ):
            action.setIconText(short)
            action.setIcon(toolbar_icon(icon, theme, fallback))
        self.copy_files_action = QAction(self.tr("Copy files to clipboard"), self)
        self.copy_files_action.setShortcut(QKeySequence("Ctrl+C"))
        self.paste_action = QAction(self.tr("Paste files from clipboard"), self)
        self.paste_action.setShortcut(QKeySequence("Ctrl+V"))
        self.copy_names_action = QAction(self.tr("Copy full names to clipboard"), self)
        self.clipboard_actions = [
            self.copy_files_action,
            self.paste_action,
            self.copy_names_action,
        ]
        for action, slot in zip(
            self.clipboard_actions,
            (self.clipboard.copy, self.clipboard.paste, self.clipboard.copy_names),
            strict=True,
        ):
            action.triggered.connect(lambda _=False, s=slot: s())
            # Only while the list has focus: text fields keep their own Ctrl+C and Ctrl+V.
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            self.view.addAction(action)
        self.commands = [
            self.add_action,
            self.extract_action,
            self.extract_now_action,
            self.test_action,
            self.protect_action,
        ]
        self.import_action = QAction(self.tr("&Import WinRAR key…"), self)
        self.import_action.triggered.connect(lambda _=False: self.choose_key())
        self.import_action.setVisible(self._license is not None)
        self.engine_action = QAction(self.tr("Get &RAR…"), self)
        self.engine_action.triggered.connect(lambda _=False: self.offer_engine())
        self._show_engine_action()
        self.hidden_action = QAction(self.tr("Show &hidden files"), self)
        self.hidden_action.setCheckable(True)
        self.hidden_action.toggled.connect(lambda _: self._toggle_hidden())
        # Only the user's own choice is stored, not a change made to show something.
        self.hidden_action.triggered.connect(self._save_hidden)
        self.settings_action = QAction(self.tr("Settings…"), self)
        self.settings_action.setShortcut(QKeySequence("Ctrl+S"))
        self.settings_action.triggered.connect(lambda _=False: self.show_settings())
        self.selector = Selector(self.view, self.model, self, self.focus_list)
        keys = {
            Qt.Key.Key_Plus: self.selector.select_group,
            Qt.Key.Key_Minus: self.selector.deselect_group,
            Qt.Key.Key_Asterisk: self.selector.invert,
        }
        for view in (self.view, self.list_view):
            view.keypad_pressed.connect(lambda key: keys[Qt.Key(key)]())
        # No shortcuts: "+" on the main keyboard would then trigger them.
        self.selection_actions = []
        for text, slot in (
            (self.tr("Select &group…"), self.selector.select_group),
            (self.tr("&Deselect group…"), self.selector.deselect_group),
            (self.tr("&Invert selection"), self.selector.invert),
        ):
            action = QAction(text, self)
            action.triggered.connect(lambda _=False, s=slot: s())
            self.selection_actions.append(action)
        values = SettingsStore().load()
        self.flat_action = QAction(self.tr("&Flat view"), self)
        self.flat_action.setCheckable(True)
        self.flat_action.setChecked(bool(values["flat_view"]))
        self.flat_action.setShortcut(QKeySequence("Ctrl+H"))
        self.flat_action.toggled.connect(lambda _: self._toggle_flat())
        self.flat_action.triggered.connect(lambda on: self._save_view("flat_view", on))
        self.comment_pane_action = QAction(self.tr("&Comment pane"), self)
        self.comment_pane_action.setCheckable(True)
        self.comment_pane_action.setChecked(bool(values["comment_pane"]))
        self.comment_pane_action.toggled.connect(lambda _: self._update_comment())
        self.comment_pane_action.triggered.connect(lambda on: self._save_view("comment_pane", on))
        self.details_action = QAction(self.tr("&Details"), self)
        self.list_action = QAction(self.tr("&List"), self)
        self.view_mode_group = QActionGroup(self)
        for action in (self.details_action, self.list_action):
            action.setCheckable(True)
            self.view_mode_group.addAction(action)
        self.list_action.toggled.connect(self._show_as_list)
        # Choosing Details unchecks List; either way the stored value is List's state.
        self.view_mode_group.triggered.connect(
            lambda _: self._save_view("list_view", self.list_action.isChecked())
        )
        self.details_action.setChecked(True)
        self.list_action.setChecked(bool(values["list_view"]))
        # Our own key, not WinRAR's: F3 is Find.
        self.filter_action = QAction(self.tr("Find in archive"), self)
        self.filter_action.setShortcut(QKeySequence("Ctrl+E"))
        self.filter_action.triggered.connect(lambda _=False: self._focus_filter())
        self.addAction(self.filter_action)
        about = QAction(self.tr("&About {name}").format(name=APP_NAME), self)
        about.triggered.connect(lambda _=False: self.show_about())

        self.favorites = Favorites(self)

        # The mnemonics avoid the letters that are Alt shortcuts in WinRAR.
        menus: tuple[tuple[str, list[QAction]], ...] = (
            (
                self.tr("&File"),
                [
                    self.open_action,
                    self.copy_action,
                    self.password_action,
                    self.print_action,
                    *self.clipboard_actions,
                    self.select_all_action,
                    self.back_action,
                    self.forward_action,
                    self.up_action,
                    self.navigation.disk_action,
                    self.navigation.root_action,
                    quit_action,
                ],
            ),
            (
                self.tr("&Commands"),
                [
                    *self.commands[:4],
                    *self.edit_actions,
                    *self.commands[4:],
                    *self.selection_actions,
                ],
            ),
            (
                self.tr("T&ools"),
                [
                    self.wizard_action,
                    self.repair_action,
                    self.reconstruct_action,
                    self.convert_action,
                    self.sfx_action,
                    self.find_action,
                    self.info_action,
                    self.scan_action,
                    self.report_action,
                    self.benchmark_action,
                ],
            ),
            (self.tr("Favorite&s"), []),  # filled by self.favorites
            (self.tr("Optio&ns"), [self.hidden_action, self.settings_action]),
            (
                self.tr("&Help"),
                [help_topics.action(self), self.engine_action, self.import_action, about],
            ),
        )
        for title, actions in menus:
            made = self.menuBar().addMenu(title)
            made.addActions(actions)
            if quit_action in actions:
                self.favorites.fill_history(made, quit_action)
            if not actions:
                self.favorites.fill_menu(made)
            if self.settings_action in actions:
                self.encoding_menu = self._make_encoding_menu()
                self.encoding_menu.setEnabled(False)  # until an archive is open
                made.insertMenu(self.settings_action, self.encoding_menu)
                file_list = QMenu(self.tr("&File list"), self)
                file_list.addActions([self.details_action, self.list_action])
                file_list.addSeparator()
                file_list.addActions([self.flat_action, self.comment_pane_action])
                made.insertMenu(self.encoding_menu.menuAction(), file_list)
        # Those with a shortcut that works only while the list has focus.
        self.list_view.addActions(self.view.actions())
        toolbar = QToolBar(self.tr("Main toolbar"))
        toolbar.setIconSize(QSize(48, 48))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.toolbar = toolbar
        toolbar.addActions(
            [
                self.add_action,
                self.extract_action,
                self.test_action,
                self.view_action,
                self.delete_action,
                self.find_action,
                self.wizard_action,
                self.info_action,
            ]
        )
        self.repair_separator = toolbar.addSeparator()
        toolbar.addAction(self.repair_action)
        self.addToolBar(toolbar)

    def _active_view(self) -> _EntryView | _EntryList:
        return self.list_view if self.list_action.isChecked() else self.view

    def focus_list(self) -> None:
        self._active_view().setFocus()

    def _show_as_list(self, as_list: bool) -> None:
        old = self.views.currentWidget()
        new = self.list_view if as_list else self.view
        focused = old is not None and old.hasFocus()
        selection = self.view.selectionModel()
        current = selection.currentIndex()
        if current.isValid():
            # The list shows only this column and ignores a cursor in another.
            current = current.siblingAtColumn(NAME)
            selection.setCurrentIndex(current, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.views.setCurrentWidget(new)
        if current.isValid():
            new.scrollTo(current)
        if focused:
            new.setFocus()

    def can(self) -> Capability:
        """What can be done here: formats differ, so an open archive decides."""
        if self.listing is not None:
            can = self._backend.abilities(self.listing.format_name)
            # Editing reads the names as stored and could hit another entry (ADR 0013).
            changing = Capability.EDIT | Capability.COMMENT
            return can & ~changing if self.listing.name_encoding else can
        return self._backend.capabilities

    # Name encoding

    def _make_encoding_menu(self) -> QMenu:
        menu = QMenu(self.tr("Name encoding"), self)
        self.encoding_group = QActionGroup(self)
        labels = [
            ("", self.tr("As stored (UTF-8)")),
            ("CP437", self.tr("CP437 (DOS, US)")),
            ("CP850", self.tr("CP850 (DOS, Western Europe)")),
            ("CP852", self.tr("CP852 (DOS, Central Europe)")),
            ("CP866", self.tr("CP866 (DOS, Cyrillic)")),
        ]
        listed = {code for code, _ in labels}
        labels += [(c, _WINDOWS_NAMES.get(c, c)) for c in NAME_ENCODINGS if c not in listed]
        for code, label in labels:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not code)
            action.setData(code)
            self.encoding_group.addAction(action)
        self.encoding_group.triggered.connect(lambda a: self.read_names_as(a.data()))
        return menu

    def read_names_as(self, encoding: str) -> None:
        """List the open archive again, with its names read in this code page."""
        self._check_encoding()  # the mark moves when the new list is shown
        if self.in_archive:
            self.open_path(self.archive, password=self._password, name_encoding=encoding)

    def _check_encoding(self) -> str:
        current = self.listing.name_encoding if self.listing is not None else ""
        for action in self.encoding_group.actions():
            action.setChecked(action.data() == current)
        return current

    def encoding_of(self, archive: Path) -> str:
        """The code page for extracting ``archive``, asked when the job is ordered."""
        if self.listing is None or archive != Path(self.archive):
            return ""
        return self.listing.name_encoding

    def _show_encoding(self) -> None:
        """After the open archive changed: update the menu and the status bar."""
        current = self._check_encoding()
        self.encoding_menu.setEnabled(self.in_archive)
        shown = _WINDOWS_NAMES.get(current, current)
        text = self.tr("Names read as {encoding}").format(encoding=shown)
        self.encoding_label.setText(text if current else "")
        self.encoding_label.setVisible(bool(current))

    # Loading

    def open_path(
        self,
        path: str | Path,
        *,
        inner: str = "",
        password: str | None = None,
        activated: DiskEntry | None = None,
        history: str = "push",
        select: str = "",
        name_encoding: str | None = None,
    ) -> None:
        """Open a folder or an archive. What it is gets decided in the worker."""
        self._generation += 1
        if self.password_dialog is not None:
            self.password_dialog.close()
        text = os.fspath(path)
        if not text.startswith("/"):
            text = os.path.join(os.getcwd(), text)
        if password is None and self.in_archive and text == self.archive:
            password = self._password
        request = _Request(text, self._generation, inner, password, activated, history, select)
        if name_encoding is None:  # reading the open archive again keeps its code page
            kept = self.listing is not None and text == self.archive
            name_encoding = self.listing.name_encoding if kept and self.listing else ""
        request.name_encoding = name_encoding
        name = os.path.basename(text) or text
        self.status.setText(self.tr("Reading {name}…").format(name=escape_text(name)))
        thread = threading.Thread(
            target=_run_job,
            args=(self._backend, self._lister, request, self._signals),
            daemon=True,  # a hung mount must not stop the application from quitting
        )
        self._threads = [t for t in self._threads if t.is_alive()]
        self._threads.append(thread)
        thread.start()

    def wait_for_jobs(self, timeout: float = 10.0) -> None:
        for thread in self._threads:
            thread.join(timeout)
        self.jobs.wait(timeout)
        self.background.wait(timeout)
        if self.find_dialog is not None:
            self.find_dialog.background.wait(timeout)

    def show_settings(self) -> None:
        if self.settings_dialog is not None:
            return
        dialog = SettingsDialog(self)
        self.settings_dialog = dialog

        def finished(_: int) -> None:
            self.settings_dialog = None
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()

    def _save_hidden(self, shown: bool) -> None:
        try:
            SettingsStore().save({"show_hidden": shown})
        except OSError:
            self._tell(self.tr("Settings"), self.tr("The settings could not be saved."))

    def set_exact_sizes(self, exact: bool) -> None:
        self.model.set_exact_sizes(exact)
        if exact:  # the numbers are longer than "1.5 GiB"
            header = self.view.horizontalHeader()
            for column in (SIZE, PACKED):
                header.resizeSection(column, max(header.sectionSize(column), EXACT_WIDTH))

    def show_find(self) -> None:
        if self.find_dialog is None:
            self.find_dialog = FindDialog(self)
        dialog = self.find_dialog
        if not dialog.isVisible():
            dialog.prepare()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def stop_finding(self) -> None:
        """Before quitting: an engine unpacking for a search must end."""
        if self.find_dialog is not None:
            self.find_dialog.stop()
            self.find_dialog.background.wait(2.0)

    def _on_done(self, result: _Result) -> None:
        request = result.request
        if request.generation != self._generation:
            return
        self._update_selection()
        if result.entries is not None:
            self._show_disk(request, result.entries)
        elif result.listing is not None and result.tree is not None:
            self._show_archive(request, result)
        elif result.error is not None:
            self._show_error(request, result.error)
        elif result.os_error:
            self._set_notice(f"{escape_text(request.path)}: {result.os_error}")
            self._fall_back(request)
        elif result.other_file:
            damaged = ARCHIVE_NAME.search(request.path) is not None
            if request.activated is not None and not self.in_archive and not damaged:
                self._opener(request.activated)
            else:
                text = (
                    self.tr("{path} is damaged or is not an archive.")
                    if damaged
                    else self.tr("{path} is not an archive.")
                )
                self._set_notice(
                    text.format(path=escape_text(request.path)),
                    repair=Path(request.path) if damaged else None,
                )
                self._fall_back(request)
        self.listing_finished.emit()

    def _fall_back(self, request: _Request) -> None:
        """If the very first open failed, show the folder it was in."""
        parent = os.path.dirname(request.path)
        if not self.cwd and not self.in_archive and parent != request.path:
            self.open_path(parent, select=os.path.basename(request.path))

    def _record(self, request: _Request, current: str | Folder) -> None:
        if request.history == "back" and self._back:
            self._back.pop()
            self._forward.append(current)
        elif request.history == "forward" and self._forward:
            self._forward.pop()
            self._back.append(current)
        elif request.history == "push":
            self._back.append(current)
            self._forward.clear()

    def _show_disk(self, request: _Request, entries: list[DiskEntry]) -> None:
        if self.in_archive or not self.cwd:
            self._back.clear()
            self._forward.clear()
        elif request.path != self.cwd:
            self._record(request, self.cwd)
        self.archive, self.listing, self.tree = "", None, ArchiveTree()
        self._show_encoding()
        self._password = None
        self.folder = self.tree.root
        self.cwd, self._disk = request.path, entries
        if not request.select:  # after "up" or closing, an old notice may stay
            self._set_notice("")
        self._apply_mode()
        self._show_folder(request.select)
        self.focus_list()
        if self.status_after:  # about what was just done here
            self.status.setText(self.status_after)
            self.status_after = ""

    def _show_archive(self, request: _Request, result: _Result) -> None:
        listing, tree, password = result.listing, result.tree, result.password
        if listing is None or tree is None:
            return
        # Reading the same archive again without a password does not forget it.
        if password is not None or request.path != self.archive:
            self._password = password
        self.archive, self.listing, self.tree = request.path, listing, tree
        self._show_encoding()
        if not self.cwd:
            self.cwd = os.path.dirname(request.path)
        self.folder = tree.root
        self._back.clear()
        self._forward.clear()
        self.favorites.opened(self.archive)
        warnings = plain_warnings(
            [w for w in listing.warnings if not (result.missing and "volume is missing" in w)]
        )
        if result.missing:
            text = self.tr("{name} is missing, so the list is incomplete.")
            warnings.insert(0, text.format(name=escape_text(result.missing)))
        if listing.names_not_utf8 and not listing.name_encoding:
            warnings.append(
                self.tr(
                    "Some names are not UTF-8; choose Options → Name encoding if they look wrong."
                )
            )
        if result.redirected:
            text = self.tr("Opened from {name}, the first volume.")
            warnings.insert(0, text.format(name=escape_text(os.path.basename(request.path))))
        technical = [escape_text(w) for w in listing.warnings[:_MAX_WARNINGS_SHOWN]]
        hidden = len(listing.warnings) - len(technical)
        if hidden > 0:
            technical.append(self.tr("…and {count} more warnings").format(count=hidden))
        if request.inner:
            found = tree.find(request.inner)
            if found is None:
                warnings.append(self._no_folder(request.inner))
            else:
                self.folder = found
        self._set_notice(
            "\n".join(warnings),
            "\n".join(technical),
            repair=Path(request.path) if listing.damaged else None,
        )
        self._apply_mode()
        self._show_folder(request.select)
        self.focus_list()

    def _show_error(self, request: _Request, error: ArchiveError) -> None:
        if error.kind in (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD):
            self._ask_password(request, error.kind is ErrorKind.WRONG_PASSWORD)
            return
        if error.kind is ErrorKind.ENGINE_MISSING and self._can_get_engine():
            self.tell_engine_missing()
            self._fall_back(request)
            return
        name = escape_text(os.path.basename(request.path))
        offer = error.kind in _DAMAGE and ARCHIVE_NAME.search(request.path) is not None
        message = error_text(error.kind)
        if error.kind is ErrorKind.ENCODING and request.name_encoding:
            text = self.tr("The names cannot be read as {encoding}.")
            message = text.format(encoding=request.name_encoding)
        self._set_notice(
            f"{name}: {message}",
            escape_text(error.detail[:500]),
            repair=Path(request.path) if offer else None,
        )
        self._fall_back(request)

    def _ask_password(self, request: _Request, wrong: bool) -> None:
        dialog = PasswordDialog(os.path.basename(request.path), wrong, self)
        self.password_dialog = dialog
        generation = self._generation

        def finished(result: int) -> None:
            password = dialog.take_password()
            self.password_dialog = None
            dialog.deleteLater()
            if generation != self._generation:
                return
            if result == QDialog.DialogCode.Accepted:
                self.open_path(
                    request.path,
                    inner=request.inner,
                    password=password,
                    select=request.select,
                    name_encoding=request.name_encoding,
                )
            else:
                self._fall_back(request)

        dialog.finished.connect(finished)
        dialog.open()

    def _set_notice(self, text: str, details: str = "", repair: Path | None = None) -> None:
        self._repair_target = repair
        # The notice may be about another file than the archive that is open.
        about_open = repair is not None and str(repair) == self.archive
        can = self.can() if about_open else self._backend.capabilities
        offer = repair is not None and bool(can & Capability.REPAIR)
        self.repair_button.setVisible(offer)
        self.engine_button.setVisible(False)
        self.notice_label.setText(text)
        self.details.setPlainText(details)
        self.details_button.setChecked(False)
        self.details_button.setVisible(bool(details))
        self.details.hide()
        self.notice.setVisible(bool(text))

    def _can_get_engine(self) -> bool:
        return self.installer is not None and self.installer.supported()

    def _show_engine_action(self) -> None:
        """For as long as RAR archives cannot be created and Day 41 can help."""
        creatable = self._backend.creatable
        self.engine_action.setVisible(
            self._can_get_engine() and not any(f.name == RAR.name for f in creatable)
        )

    def engine_missing_text(self) -> str:
        if not self._can_get_engine():
            return error_text(ErrorKind.ENGINE_MISSING)
        return self.tr(
            "RARLAB's rar program is not installed, so some things cannot be done with RAR "
            "archives. Choose “Get RAR…” in the Help menu to get it. ZIP, 7z and TAR work "
            "without it."
        )

    def tell_engine_missing(self) -> None:
        self._set_notice(self.engine_missing_text())
        self.engine_button.setVisible(self._can_get_engine())

    def offer_engine(self, then: Callable[[bool], object] | None = None) -> None:
        """``then`` hears whether the engine was installed."""
        if self.installer is None or self.engine_dialog is not None:
            return
        dialog = EngineDialog(self.installer, self)
        self.engine_dialog = dialog

        def finished(result: int) -> None:
            self.engine_dialog = None
            installed = result == QDialog.DialogCode.Accepted
            if installed:
                self._backend.forget_engine()
                self._set_notice("")
                self._show_engine_action()
                self._update_actions()
            if then is not None:
                then(installed)
            elif installed:
                self.refresh_license()

        dialog.finished.connect(finished)
        dialog.open()

    def _no_folder(self, path: str) -> str:
        return self.tr("No such folder: {path}").format(path=escape_text(path))

    def _choose_archive(self) -> None:
        dialog = QFileDialog(self, self.tr("Open archive"))
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        archives = self.tr("Archives ({patterns})").format(patterns=_PATTERNS)
        dialog.setNameFilters([archives, self.tr("All files (*)")])
        dialog.fileSelected.connect(lambda name: self.open_path(name))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def _drag_out(self) -> None:
        """Out of an archive the files are extracted first, then dragged as disk files."""
        if self.in_archive:
            paths = self.clipboard.drag_from_archive()
            # Extraction took time; a drag that starts after the button was let go
            # would follow the pointer with nothing to drop it on.
            if paths and not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
                self.status.setText(
                    self.tr("The files are ready. Hold the mouse button and drag again.")
                )
                return
        else:
            paths = [Path(n.path) for n in self._selected() if isinstance(n, DiskEntry)]
        if paths:
            # The view as source: drops on this window are then ignored, so the
            # temporary copies are never added to the open archive.
            drag = QDrag(self._active_view())
            drag.setMimeData(file_data(paths))
            drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.source() in (self.view, self.list_view):
            return
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.source() in (self.view, self.list_view):
            return
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        if not self.in_archive:
            self.open_path(paths[0])
            return
        archive = self.archive

        def looked(opens: object) -> None:
            if opens is True:
                self.open_path(paths[0])
            elif self.archive == archive:
                self._add_dropped(paths)

        # One archive is opened, as when no archive is open. Anything else is added.
        self.background.run(lambda: len(paths) == 1 and self._backend.can_open(paths[0]), looked)

    def _add_dropped(self, paths: list[Path]) -> None:
        if self.listing is not None and self.listing.locked:
            self._set_notice(error_text(ErrorKind.LOCKED))
        elif self.can() & Capability.UPDATE:
            self.flows.paste_into_archive(paths, self.folder.path)

    # Navigation

    def navigate(self, folder: Folder) -> None:
        """Go to a folder inside the open archive."""
        if folder is not self.folder and not self.flat:  # flat view has no folders
            self._back.append(self.folder)
            self._forward.clear()
            self.folder = folder
        self._show_folder()

    def go_back(self) -> None:
        self._step(self._back, self._forward, "back")

    def go_forward(self) -> None:
        self._step(self._forward, self._back, "forward")

    def _step(self, source: list[str | Folder], target: list[str | Folder], direction: str) -> None:
        if not source:
            return
        place = source[-1]
        if isinstance(place, str):
            self.open_path(place, history=direction)
        else:
            source.pop()
            target.append(self.folder)
            self.folder = place
            self._show_folder()

    def go_up(self) -> None:
        if not self.in_archive:
            parent = os.path.dirname(self.cwd)
            if self.cwd and parent != self.cwd:
                self.open_path(parent, select=os.path.basename(self.cwd))
            return
        child = self.folder
        if child.parent is None:  # close the archive, select it in its folder
            self.open_path(os.path.dirname(self.archive), select=os.path.basename(self.archive))
        else:
            self.navigate(child.parent)
            self._select(child.name)

    def _activate(self, index: QModelIndex) -> None:
        node = self.model.node(index.row())
        if node is None:
            self.go_up()
        elif isinstance(node, Folder):
            self.navigate(node)
        elif isinstance(node, DiskEntry):
            self.open_path(node.path, activated=None if node.is_dir else node)
        elif self.can() & Capability.EXTRACT:
            self.editing.open_entry(node)

    def address_text(self) -> str:
        if not self.in_archive:
            return escape_text(self.cwd)
        inner = self.folder.path
        return escape_text(f"{self.archive}/{inner}" if inner else self.archive)

    def _address_entered(self) -> None:
        text = self.address.text()
        if text == self.address_text():
            self.focus_list()
            return
        if self.in_archive:
            # Text under the archive's own path is only ever looked up in the
            # archive, so a crafted name can never lead to a path on disk.
            for prefix in (self.archive, escape_text(self.archive)):
                if text == prefix or text.startswith(prefix + "/"):
                    self._go_inside(text[len(prefix) :])
                    return
            if not text.startswith(("/", "~")):
                self._go_inside(text)
                return
        if text:
            path = os.path.expanduser(text)
            self.open_path(path if path.startswith("/") else os.path.join(self.cwd, path))

    def _go_inside(self, path: str) -> None:
        folder = self.tree.find(path)
        if folder is None:
            self._set_notice(self._no_folder(path))
        else:
            self.navigate(folder)
            self.focus_list()

    def _apply_mode(self) -> None:
        inside = self.in_archive
        self.columns.apply(inside)
        self.flat_action.setEnabled(inside)
        self.filter_action.setEnabled(inside)
        self.info_action.setEnabled(True)
        self.password_action.setEnabled(inside)
        self.search.setEnabled(inside)
        self._update_title()
        self._update_comment()

    def _update_comment(self) -> None:
        comment = self.listing.comment if self.listing is not None else ""
        self.comment_pane.setPlainText(printable(comment))
        self.comment_pane.setVisible(bool(comment) and self.comment_pane_action.isChecked())

    def _update_title(self) -> None:
        title = APP_NAME
        if self.in_archive:
            title = f"{escape_text(os.path.basename(self.archive))} - {APP_NAME}"
        state = self.license_state
        if state is not None and not state.registered and state.day is not None:
            if state.licensed:
                suffix = self.tr("(evaluation copy, day {day} of {days})")
            else:
                suffix = self.tr("(evaluation copy, evaluation period over)")
            title += " " + suffix.format(day=state.day, days=EVALUATION_DAYS)
        self.setWindowTitle(title)

    def _visible_disk(self) -> list[DiskEntry]:
        if self.hidden_action.isChecked():
            return self._disk
        return [e for e in self._disk if not e.hidden]

    def _toggle_hidden(self) -> None:
        if not self.in_archive and self.cwd:
            self._show_folder()

    def _save_view(self, key: str, value: bool) -> None:
        try:
            SettingsStore().save({key: value})
        except OSError:
            self._settings_not_saved()

    def _settings_not_saved(self) -> None:
        self._tell(self.tr("Settings"), self.tr("The settings could not be saved."))

    @property
    def flat(self) -> bool:
        return self.in_archive and self.flat_action.isChecked()

    def _toggle_flat(self) -> None:
        """Show the open archive the other way, from the tree already read.

        Nothing is listed again, so a listing on its way is not disturbed.
        """
        if not self.in_archive:
            return
        # In an archive the history holds only folders, which flat view has none of.
        self._back.clear()
        self._forward.clear()
        if self.search.text():
            if self.flat:
                self.folder = self.tree.root
            self.address.setText(self.address_text())
            self.run_search()
            self._update_actions()
        else:
            self._show_folder()

    def _focus_filter(self) -> None:
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _show_folder(self, select: str = "") -> None:
        """Show ``self.folder``, or the disk folder.

        In flat view an archive shows all its files with their paths, and the
        current folder is always its root: that is where Add and Paste put
        files, and ".." leaves the archive. Folders, empty ones too, are not rows.
        """
        if self.flat:
            # ``select`` was a name in the folder asked for.
            if select and self.folder.path:
                select = f"{self.folder.path}/{select}"
            self.folder = self.tree.root
        self._search_timer.stop()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.address.setText(self.address_text())
        if self.flat:
            files = [n for n in self.tree.walk() if not n.is_dir]
            self.model.set_nodes(files, show_path=True, parent_row=True)
        elif self.in_archive:
            self.model.set_nodes(self.folder.children, parent_row=True)
        else:
            has_parent = os.path.dirname(self.cwd) != self.cwd
            self.model.set_nodes(self._visible_disk(), parent_row=has_parent)
        self._select_first()
        if select:
            self._select(select)
        self._update_actions()
        self._update_status()
        self.navigation.folder_shown()

    def _select(self, name: str) -> None:
        row = self.model.row_of(name)
        if row >= 0:
            index = self.model.index(row, NAME)
            # Not selectRow: it does nothing dependable on a hidden table.
            flags = QItemSelectionModel.SelectionFlag
            self.view.selectionModel().setCurrentIndex(index, flags.ClearAndSelect | flags.Rows)
            self._active_view().scrollTo(index)

    def _select_first(self) -> None:
        """Put the cursor on the first real row, or on ".." if there is none."""
        rows = self.model.rowCount()
        if rows:
            row = min(self.model.offset, rows - 1)
            self.view.selectionModel().setCurrentIndex(
                self.model.index(row, 0), QItemSelectionModel.SelectionFlag.NoUpdate
            )
        self._active_view().scrollTo(self.model.index(0, NAME))

    def run_search(self) -> None:
        self._search_timer.stop()
        if not self.in_archive:
            return
        needle = self.search.text().casefold()
        if not needle:
            self._show_folder()
            return
        hits: list[Node] = [
            n
            for n in self.tree.walk()
            if needle in n.name.casefold() and not (self.flat and n.is_dir)
        ]
        self.model.set_nodes(hits, show_path=True)
        self._select_first()
        self._update_status()
        self.status.setText(
            self.tr("1 match")
            if len(hits) == 1
            else self.tr("{count} matches").format(count=len(hits))
        )

    def _update_actions(self) -> None:
        self.back_action.setEnabled(bool(self._back))
        self.forward_action.setEnabled(bool(self._forward))
        self.up_action.setEnabled(self.in_archive or os.path.dirname(self.cwd) != self.cwd)
        self._update_commands()

    def _update_commands(self) -> None:
        """No file is touched here: the worker finds out what is an archive."""
        can = self.can()
        inside = self.in_archive
        idle = not self.jobs.busy
        nodes = self._selected()
        files = any(not n.is_dir for n in nodes)
        writing = Capability.UPDATE if inside else Capability.CREATE
        locked = self.listing is not None and self.listing.locked
        add = bool(can & writing) and (not locked if inside else bool(nodes))
        extract = bool(can & Capability.EXTRACT) and (inside or files)
        test = bool(can & Capability.TEST) and (inside or files)
        for action, needed, enabled in (
            (self.add_action, Capability.CREATE | Capability.UPDATE, add),
            (self.extract_action, Capability.EXTRACT, extract),
            (self.extract_now_action, Capability.EXTRACT, extract),
            (self.test_action, Capability.TEST, test),
        ):
            action.setVisible(bool(can & needed))
            action.setEnabled(enabled)  # these wait for a running job
        for action, needed, pattern in (
            (self.repair_action, Capability.REPAIR, ARCHIVE_NAME),
            (self.protect_action, Capability.RECOVERY_RECORD, ARCHIVE_NAME),
            (self.reconstruct_action, Capability.RECOVERY_VOLUMES, VOLUME_NAME),
        ):
            action.setVisible(bool(can & needed))
            action.setEnabled(idle and self._target(pattern) is not None)
        self.repair_separator.setVisible(self.repair_action.isVisible())
        self._update_editing(idle)

    def _update_editing(self, idle: bool) -> None:
        can = self.can()
        inside = self.in_archive
        nodes = self._selected()
        one_file = len(nodes) == 1 and not nodes[0].is_dir
        locked = self.listing is not None and self.listing.locked
        editable = bool(can & Capability.EDIT) and not locked
        for action, visible, enabled in (
            (self.view_action, not inside or bool(can & Capability.EXTRACT), one_file),
            (
                self.delete_action,
                not inside or bool(can & Capability.EDIT),
                bool(nodes) and (not inside or editable),
            ),
            (
                self.rename_action,
                not inside or bool(can & Capability.EDIT),
                len(nodes) == 1 and (not inside or editable),
            ),
            (
                self.comment_action,
                bool(can & Capability.COMMENT),
                editable if inside else self.editing.comment_target() is not None,
            ),
            (
                self.lock_action,
                bool(can & Capability.LOCK),
                inside and not locked and bool(can & Capability.LOCK),
            ),
        ):
            action.setVisible(visible)
            action.setEnabled(idle and enabled)
        self.remove_action.setEnabled(self.delete_action.isEnabled())
        volume = self.listing is not None and self.listing.volume
        self.copy_action.setEnabled(inside and not volume)

    def _update_status(self) -> None:
        nodes = self.model.rows
        files = [n for n in nodes if not n.is_dir]
        folders = len(nodes) - len(files)
        size = format_size(sum(n.size for n in files))
        count = self.tr("1 file") if len(files) == 1 else self.tr("{n} files").format(n=len(files))
        below = self.tr("1 folder") if folders == 1 else self.tr("{n} folders").format(n=folders)
        self.totals.setText(f"{count}, {size} | {below}")
        self._update_selection()

    def _update_selection(self) -> None:
        count = size = 0
        # Ranges, not selectedRows(): that is slow with everything selected.
        selection = self.view.selectionModel().selection()
        for part in (selection.at(i) for i in range(selection.count())):
            for row in range(max(part.top(), self.model.offset), part.bottom() + 1):
                node = self.model.node(row)
                if node is not None:
                    count += 1
                    size += node.size
        text = self.tr("1 selected, {size}") if count == 1 else self.tr("{count} selected, {size}")
        self.status.setText(text.format(count=count, size=format_size(size)) if count else "")
        self._update_commands()

    # Commands

    _update_capability = Capability.UPDATE
    _warning_kind = ErrorKind.WARNING
    _stored_paths = staticmethod(stored_paths)

    def _selected(self) -> list[Node | DiskEntry]:
        rows: set[int] = set()
        selection = self.view.selectionModel().selection()
        for part in (selection.at(i) for i in range(selection.count())):
            rows.update(range(max(part.top(), self.model.offset), part.bottom() + 1))
        nodes = (self.model.node(row) for row in sorted(rows))
        return [n for n in nodes if n is not None]

    def _context_menu(self, position: QPoint) -> None:
        self.context_menu = QMenu(self)
        self.context_menu.addActions(self.commands)
        self.context_menu.addActions(self.edit_actions)
        self.context_menu.addActions(self.clipboard_actions)
        self.context_menu.addActions([self.repair_action, self.reconstruct_action])
        self.context_menu.popup(self._active_view().viewport().mapToGlobal(position))

    def add_files(self) -> None:
        self.flows.add_files()

    def add_to_open_archive(self, names: list[str]) -> None:
        self.flows.add_to_open_archive(names)

    def _archives(self) -> list[Path]:
        if self.in_archive:
            return [Path(self.archive)]
        chosen = self._selected()
        files = [Path(n.path) for n in chosen if isinstance(n, DiskEntry) and not n.is_dir]
        return one_per_set(files)

    def _entries(self) -> list[str] | None:
        if not self.in_archive:
            return None
        nodes = [n for n in self._selected() if isinstance(n, Node)]
        return stored_paths(nodes) if nodes else None

    def extract_to(self) -> None:
        self.flows.extract_to()

    def extract_now(self) -> None:
        self.flows.extract_now()

    def test_files(self, archives: list[Path] | None = None) -> None:
        """``archives`` given: all of each. Else what is selected in the window."""
        entries = None
        if archives is None:
            archives, entries = self._archives(), self._entries()

        def task(archive: Path) -> Task:
            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                self._require_archive(archive)
                return self.flows.on_set(
                    archive, lambda start: self._backend.test(start, password, progress, control)
                )

            title = self.tr("Testing archive {name}").format(name=archive.name)
            return Task(title, archive.name, run, target=archive)

        self._start_reading("test", [task(a) for a in archives], entries)

    def _require_archive(self, archive: Path) -> None:
        """Runs in the worker."""
        if not self._backend.can_open(archive):
            raise ArchiveError(ErrorKind.BAD_ARCHIVE)

    # Repair and recovery

    def _target(self, pattern: re.Pattern[str]) -> Path | None:
        """The one archive a recovery command would work on, judged by name."""
        if self.in_archive:
            volume = self.listing is not None and self.listing.volume
            if pattern is VOLUME_NAME and volume:
                return Path(self.archive)
            return Path(self.archive) if pattern.search(self.archive) else None
        nodes = self._selected()
        if len(nodes) != 1:
            return None
        node = nodes[0]
        if not isinstance(node, DiskEntry) or node.is_dir:
            return None
        if not pattern.search(node.name):
            # "x.rar" is the first volume of an old-style set if "x.r00" is beside it.
            following = f"{node.name[:-4]}.r00".lower()
            old = node.name.lower().endswith(".rar") and any(
                e.name.lower() == following for e in self._disk
            )
            if pattern is not VOLUME_NAME or not old:
                return None
        return Path(node.path)

    def repair_archive(self) -> None:
        target = self._target(ARCHIVE_NAME)
        if target is not None:
            self._show_repair(target)

    def _repair_offered(self) -> None:
        target = self._repair_target
        if target is not None:
            self._show_repair(target)

    def _show_repair(self, target: Path) -> None:
        if self.repair_dialog is not None:
            return
        dialog = RepairDialog(target, self)
        self.repair_dialog = dialog

        def finished(result: int) -> None:
            self.repair_dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                return
            options = RepairOptions(target, dialog.destination())

            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                options.password = password
                return self._backend.repair(options, progress, control)

            title = self.tr("Repairing {name}").format(name=target.name)
            self._start_on("repair", Task(title, target.name, run), target)

        dialog.finished.connect(finished)
        dialog.open()

    def protect_archive(self) -> None:
        target = self._target(ARCHIVE_NAME)
        if target is not None:
            self._show_protect(target)

    def _show_protect(self, target: Path) -> None:
        if self.protect_dialog is not None:
            return
        dialog = ProtectDialog(target, self)
        self.protect_dialog = dialog
        self.background.run(lambda: target.stat().st_size, dialog.set_size)

        def finished(result: int) -> None:
            self.protect_dialog = None
            percent = dialog.percent.value()
            dialog.hide()  # not deleted at once: the size may still be on its way
            if result != QDialog.DialogCode.Accepted:
                return

            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                return self._backend.protect(target, percent, password, progress, control)

            title = self.tr("Adding recovery record to {name}").format(name=target.name)
            self._start_on("protect", Task(title, target.name, run), target)

        dialog.finished.connect(finished)
        dialog.open()

    def reconstruct_volumes(self) -> None:
        target = self._target(VOLUME_NAME)
        if target is None:
            return

        def run(
            password: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            return self._backend.reconstruct(target, password, progress, control)

        title = self.tr("Reconstructing volumes of {name}").format(name=target.name)
        task = Task(title, target.name, run)
        self._start_on("reconstruct", task, target)

    def _start_on(self, kind: str, task: Task, target: Path) -> None:
        """The open archive's password is only ever used on that archive."""
        task.target = target
        if self.session.is_open(target):
            self._start_reading(kind, [task], None)
        else:
            self._start(kind, [task])

    def _start_reading(
        self,
        kind: str,
        tasks: list[Task],
        entries: list[str] | None,
        then: Callable[[Outcome], None] | None = None,
        show: Path | None = None,
    ) -> None:
        """Use the open archive's password, asking first if the files need one."""
        if not tasks or (self.jobs.busy and kind not in QUEUEABLE):
            return
        if not self.session.is_open(tasks[0].target) or self.listing is None:
            self._start(kind, tasks, then, show)
            return
        wanted = None if entries is None else set(entries)
        locked = any(
            e.encrypted and (wanted is None or kind == "test" or e.path in wanted)
            for e in self.listing.entries
        )
        tasks[0].password = self._password
        if self._password is None and locked:
            archive = self.archive

            def answer(password: str | None) -> None:
                if password is not None and self.archive == archive:
                    tasks[0].password, tasks[0].typed = password, True
                    self._start(kind, tasks, then, show)

            self._ask_job_password(os.path.basename(archive), False, answer)
        else:
            self._start(kind, tasks, then, show)

    def _start(
        self,
        kind: str,
        tasks: list[Task],
        then: Callable[[Outcome], None] | None = None,
        show: Path | None = None,
    ) -> None:
        job = Pending(kind, tasks, then, self.archive, show)
        if not self.jobs.busy:
            self._run(job)
        elif kind in QUEUEABLE:
            self.queue.add(job)
            self.status.setText(self.tr("The job waits for the running one."))

    def _run(self, job: Pending) -> None:
        if self.countdown is not None:
            self.countdown.reject()
        self._then = job.then
        self._job_targets = [task.target for task in job.tasks]
        self.session.fill(job)
        self._show_when_done = job.show
        if self._run_began is None:
            self._run_began = time.monotonic()
        self.jobs.start(job.kind, job.tasks)
        self._update_commands()

    def _add_when_done(self, window: ProgressWindow) -> None:
        def chosen(action: str) -> None:
            self.when_done = action

        window.when_done = when_done_box(self.when_done, chosen)  # type: ignore[attr-defined]
        window.extra.addWidget(window.when_done)  # type: ignore[attr-defined]

    def _next_job(self, outcome: Outcome) -> None:
        """Start a waiting job, or do what was asked for when all are done."""
        self._all_ok &= outcome.ok and not outcome.problems
        if self.jobs.busy:
            return
        job = self.queue.take()
        if job is not None:
            self._run(job)
            return
        action, ok = self.when_done, self._all_ok
        self._tell_done(outcome, action)
        self.when_done, self._all_ok = "", True
        if action in ("sleep", "shutdown") and ok:
            self._count_down(action)

    def _tell_done(self, outcome: Outcome, action: str) -> None:
        """What was asked for, also after problems. Unasked, a notification only for a
        long run that ended while the user was in another program."""
        began, self._run_began = self._run_began, None
        if outcome.cancelled:
            return
        if action == "sound":
            attention.play_sound()
        long = began is not None and time.monotonic() - began >= attention.LONG_JOB
        if action != "notify" and (self.jobs.watched or not long):
            return
        text = self.tr("All jobs are done.") if self._all_ok else self.tr("Done, with problems.")
        attention.notify(self.tr("Day 41 is done"), text)

    def _count_down(self, action: str) -> None:
        dialog = CountdownDialog(action, self)
        self.countdown = dialog

        def finished(result: int) -> None:
            self.countdown = None
            dialog.deleteLater()
            # A changed file that was never put back would be lost by shutting down.
            if result != QDialog.DialogCode.Accepted or self.editing.check_changes(settle=False):
                return
            power = self._power or run_power

            def done(error: object) -> None:
                if isinstance(error, Exception):
                    self._tell(self.tr("When done"), self.tr("The system refused the request."))

            self.background.run(lambda: power(action), done)

        dialog.finished.connect(finished)
        dialog.open()

    def _ask_job_password(
        self, name: str, wrong: bool, answer: Callable[[str | None], None]
    ) -> QDialog:
        dialog = PasswordDialog(name, wrong, self)
        self.password_dialog = dialog

        def finished(result: int) -> None:
            password = dialog.take_password()
            if self.password_dialog is dialog:
                self.password_dialog = None
            dialog.deleteLater()
            answer(password if result == QDialog.DialogCode.Accepted else None)

        dialog.finished.connect(finished)
        dialog.open()
        return dialog

    def _job_status(self, text: str) -> None:
        self.job_button.setText(text)
        self.job_button.setVisible(bool(text))

    def _job_finished(self, outcome: Outcome) -> None:
        self._update_commands()
        if self._quitting:
            self.close()
            return
        if outcome.typed and self.session.is_open(outcome.target):
            self._password = outcome.password
        if any(self.session.is_open(target) for target in self._job_targets):
            if outcome.worst in PASSWORD_KINDS or any(
                e.kind in PASSWORD_KINDS for _, e in outcome.errors
            ):
                self._password = None
        # Show what changed, unless the user is already on the way somewhere else.
        edits = ("create", "protect", "reconstruct", "delete", "rename", "comment", "lock")
        changed = outcome.kind in (*edits, "update") or (
            outcome.kind in ("extract", "repair") and not self.in_archive
        )
        if changed and not outcome.cancelled:
            self._relist()
        then, self._then = self._then, None
        self._report(outcome)
        if then is not None:
            then(outcome)
        self._next_job(outcome)

    def _relist(self) -> None:
        """Show what changed, unless the user is already on the way somewhere else."""
        if any(t.is_alive() for t in self._threads):
            return
        if self.in_archive:
            self.open_path(
                self.archive, inner=self.folder.path, password=self._password, history="none"
            )
        elif self.cwd:
            self.open_path(self.cwd, history="none")

    def _report(self, outcome: Outcome) -> None:
        missing, self.flows.missing = self.flows.missing, []
        if outcome.cancelled and not outcome.errors and not outcome.problems:
            self.status.setText(self.tr("Cancelled"))
            return
        if self._report_recovery(outcome.report):
            return
        if outcome.ok:
            if outcome.kind == "test":
                self._tell(self.tr("Test"), self.tr("No errors found"))
            elif outcome.kind == "extract" and self._show_when_done is not None:
                path = self._show_when_done
                self._opener(DiskEntry(path.name, str(path), True))
            return
        lines = [f"{escape_text(n)}: {error_text(e.kind)}" for n, e in outcome.errors]
        if outcome.worst is not None:
            lines.append(error_text(outcome.worst))
        text = self.tr("{name} is missing.")
        lines[:0] = [text.format(name=escape_text(name)) for name in missing]
        details = [escape_text(p) for p in outcome.problems]
        details += [escape_text(e.detail[:500]) for _, e in outcome.errors if e.detail]
        self._tell(self.tr("Problems"), "\n".join(lines), "\n".join(details))

    def _report_recovery(self, report: Report | None) -> bool:
        dialog: QDialog
        if isinstance(report, RepairReport):
            dialog = RepairResultDialog(report, self._show_in_folder, self.open_path, self)
        elif isinstance(report, VolumeRepairReport):
            dialog = VolumeRepairResultDialog(report, self._show_in_folder, self)
        elif isinstance(report, ReconstructReport):
            dialog = ReconstructResultDialog(report, self)
        else:
            return False
        self.result_dialog = dialog
        dialog.open()
        return True

    def _show_in_folder(self, folder: Path) -> None:
        self._opener(DiskEntry(folder.name, str(folder), True))

    def _tell(self, title: str, text: str, details: str = "") -> None:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        if details:
            box.setDetailedText(details)
        self.message = box
        box.open()

    def _ask(
        self, title: str, text: str, yes: Callable[[], object], label: str = ""
    ) -> QMessageBox:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        accept = box.addButton(label or self.tr("&Yes"), QMessageBox.ButtonRole.YesRole)
        box.setDefaultButton(box.addButton(self.tr("&No"), QMessageBox.ButtonRole.NoRole))

        def finished(_: int) -> None:
            if box.clickedButton() is accept:
                yes()

        box.finished.connect(finished)
        self.message = box
        box.open()
        return box

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.jobs.busy:
            if self.editing.check_changes(settle=False):  # last chance to keep a change
                self._quitting = False
                event.ignore()
            else:
                self.editing.timer.stop()
                self.stop_finding()
                if self.find_dialog is not None:
                    self.find_dialog.close()
                self.temp.close()
                self.navigation.save()
                event.accept()
            return
        event.ignore()
        if not self._quitting:
            self._ask(
                self.tr("A job is running"),
                self.tr("Cancel the running job and quit?"),
                self._quit,
            )

    def _quit(self) -> None:
        self._quitting = True
        self.stop_finding()
        self.queue.clear()
        if not self.jobs.busy:
            self.close()
            return
        self.jobs.cancel()
        # An engine that does not end must not keep the window open.
        QTimer.singleShot(QUIT_WAIT_MS, self._give_up)

    def _give_up(self) -> None:
        if self._quitting and self.jobs.busy:
            self.hide()
            QApplication.quit()

    # License

    def refresh_license(self, then: Callable[[], object] | None = None) -> None:
        service = self._license
        if service is None:
            if then is not None:
                then()
            return

        def done(state: object) -> None:
            if isinstance(state, LicenseState):
                self.license_state = state
                self._update_title()
            if then is not None:
                then()

        self.background.run(service.state, done)

    def remind(self) -> None:
        """At every ordinary start once the evaluation is over, as WinRAR does."""
        if self.license_state is None or self.license_state.licensed:
            return
        box = QMessageBox(self)
        box.setWindowTitle(self.tr("Please buy a WinRAR license"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            self.tr(
                "The {days} days of evaluation are over. RARLAB's terms require a license to "
                "keep using RAR.\n\nIf you have a WinRAR key, you can import it now."
            ).format(days=EVALUATION_DAYS)
        )
        role = QMessageBox.ButtonRole.ActionRole
        import_button = box.addButton(self.tr("&Import key…"), role)
        buy_button = box.addButton(self.tr("&Buy a license"), role)
        close = box.addButton(QMessageBox.StandardButton.Close)
        box.setDefaultButton(close)
        box.setEscapeButton(close)

        def finished(_: int) -> None:
            if box.clickedButton() is import_button:
                self.choose_key()
            elif box.clickedButton() is buy_button:
                QDesktopServices.openUrl(QUrl(BUY_URL))

        box.finished.connect(finished)
        self.message = box
        box.open()

    def choose_key(self) -> None:
        dialog = QFileDialog(self, self.tr("Import WinRAR key"))
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilters([self.tr("Key files (*.key)"), self.tr("All files (*)")])
        dialog.fileSelected.connect(lambda name: self.import_key(Path(name)))
        self.file_dialog = dialog
        dialog.open()

    def import_key(self, source: Path) -> None:
        service = self._license
        if service is None:
            return

        def done(state: object) -> None:
            if isinstance(state, LicenseState) and state.registered:
                self.license_state = state
                self._update_title()
                self._tell(
                    self.tr("Key imported"),
                    self.tr("Registered to {owner}").format(owner=escape_text(state.owner)),
                )
                return
            text = self.tr("The engine did not accept this key. Nothing was changed.")
            details = ""
            if isinstance(state, ArchiveError):
                details = escape_text(state.detail[:500])
                if state.kind is ErrorKind.ENGINE_MISSING:
                    text, details = (
                        self.tr(
                            "A key can only be imported once RAR is installed. Get RAR first, "
                            "then import the key."
                        ),
                        "",
                    )
                elif state.kind is ErrorKind.OPEN:
                    text = self.tr("The key file could not be read. Nothing was changed.")
                elif state.kind is ErrorKind.WRITE:
                    text = self.tr("The key could not be saved. Nothing was changed.")
            self._tell(self.tr("Key not imported"), text, details)

        self.background.run(lambda: service.import_key(source), done)

    # Dialogs

    def show_info(self) -> None:
        from day41.ui.info import open_info

        self.info_dialog = open_info(self)

    def show_about(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("About {name}").format(name=APP_NAME))
        layout = QVBoxLayout(dialog)
        picture = QLabel()
        picture.setPixmap(app_icon().pixmap(96, 96))
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(picture)
        text = QLabel(
            self.tr(
                "{name} {version}\n\nAn independent project, not affiliated with or endorsed "
                "by RARLAB or win.rar GmbH."
            ).format(name=APP_NAME, version=__version__)
        )
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        layout.addWidget(text)
        state = self.license_state
        if state is not None and state.registered:
            owner = QLabel(self.tr("Registered to {owner}").format(owner=escape_text(state.owner)))
            owner.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(owner)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self.about_dialog = dialog
        dialog.open()
