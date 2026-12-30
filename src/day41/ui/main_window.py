"""Main window: browse disk folders and archives in one list, as in WinRAR."""

from __future__ import annotations

import gc
import os
import stat
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from urllib.parse import quote_from_bytes

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QStyle,
    QTableView,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from day41 import __version__
from day41.backends.base import ArchiveBackend
from day41.core.disk import DiskEntry, list_folder
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.tree import ArchiveTree, Folder, Node
from day41.ui.entry_model import (
    CHECKSUM,
    NAME,
    PACKED,
    EntryModel,
    escape_text,
    format_size,
    theme_icon,
)

APP_NAME = "Day 41"
SEARCH_DELAY_MS = 200
_MAX_WARNINGS_SHOWN = 5

Lister = Callable[[str], list[DiskEntry]]
Opener = Callable[[DiskEntry], None]


def app_icon() -> QIcon:
    """Empty if this Qt cannot render SVG."""
    data = resources.files("day41").joinpath("resources/day41.svg").read_bytes()
    pixmap = QPixmap()
    pixmap.loadFromData(data)
    return QIcon() if pixmap.isNull() else QIcon(pixmap)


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


@dataclass
class _Request:
    path: str
    generation: int
    inner: str = ""
    password: str | None = field(default=None, repr=False)
    activated: DiskEntry | None = None  # set when a file in the list was opened
    history: str = "push"
    select: str = ""


@dataclass
class _Result:
    request: _Request
    entries: list[DiskEntry] | None = None
    listing: ArchiveListing | None = None
    tree: ArchiveTree | None = None
    other_file: bool = False
    error: ArchiveError | None = None
    os_error: str = ""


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
        elif stat.S_ISREG(mode) and backend.can_open(Path(request.path)):
            with gc_paused():
                result.listing = backend.list_archive(Path(request.path), password)
                result.tree = ArchiveTree(result.listing.entries)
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


class _EntryView(QTableView):
    up_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Backspace or (control and key == Qt.Key.Key_PageUp):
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


class MainWindow(QMainWindow):
    listing_finished = Signal()

    def __init__(
        self,
        backend: ArchiveBackend,
        start_folder: str | None = None,
        lister: Lister = list_folder,
        opener: Opener = open_with_desktop,
    ) -> None:
        super().__init__()
        self._backend = backend
        self._lister = lister
        self._opener = opener
        self._generation = 0
        self._threads: list[threading.Thread] = []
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
        self.about_dialog: QDialog | None = None
        self._signals = _Signals()
        self._signals.done.connect(self._on_done, Qt.ConnectionType.QueuedConnection)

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
        header = self.view.horizontalHeader()
        for column, width in enumerate((340, 90, 90, 180, 150, 90)):
            header.resizeSection(column, width)
        header.setStretchLastSection(True)
        self.view.activated.connect(self._activate)
        self.view.up_requested.connect(self.go_up)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_selection())

        self._make_actions()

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
        notice_layout = QHBoxLayout(self.notice)
        notice_layout.addWidget(self.notice_label, 1)
        notice_layout.addWidget(close)
        self.notice.hide()

        address_row = QHBoxLayout()
        address_row.addWidget(up_button)
        address_row.addWidget(self.address, 1)
        address_row.addWidget(self.search)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(address_row)
        layout.addWidget(self.notice)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(central)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.totals = QLabel()
        self.totals.setTextFormat(Qt.TextFormat.PlainText)
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.totals)
        self.setAcceptDrops(True)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1000, 640)
        self._apply_mode()
        if start_folder is not None:
            self.open_path(start_folder)

    @property
    def in_archive(self) -> bool:
        return bool(self.archive)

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
            lambda: self.search.setFocus(),
            "F3",
        )
        self.info_action = add(
            self.tr("Info"),
            "dialog-information",
            sp.SP_MessageBoxInformation,
            self.show_info,
            "Alt+I",
        )
        self.hidden_action = QAction(self.tr("Show &hidden files"), self)
        self.hidden_action.setCheckable(True)
        self.hidden_action.toggled.connect(lambda _: self._toggle_hidden())
        about = QAction(self.tr("&About {name}").format(name=APP_NAME), self)
        about.triggered.connect(lambda _=False: self.show_about())

        # "Commands" is left out until one of its commands works. The mnemonics
        # avoid the letters that are Alt shortcuts in WinRAR.
        menus = (
            (
                self.tr("&File"),
                [
                    self.open_action,
                    self.select_all_action,
                    self.back_action,
                    self.forward_action,
                    self.up_action,
                    quit_action,
                ],
            ),
            (self.tr("T&ools"), [self.find_action, self.info_action]),
            (self.tr("Option&s"), [self.hidden_action]),
            (self.tr("&Help"), [about]),
        )
        for title, actions in menus:
            self.menuBar().addMenu(title).addActions(actions)
        toolbar = QToolBar(self.tr("Main toolbar"))
        toolbar.setIconSize(QSize(32, 32))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        toolbar.addActions([self.find_action, self.info_action])
        self.addToolBar(toolbar)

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
    ) -> None:
        """Open a folder or an archive. What it is gets decided in the worker."""
        self._generation += 1
        if self.password_dialog is not None:
            self.password_dialog.close()
        text = os.fspath(path)
        if not text.startswith("/"):
            text = os.path.join(os.getcwd(), text)
        request = _Request(text, self._generation, inner, password, activated, history, select)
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

    def _on_done(self, result: _Result) -> None:
        request = result.request
        if request.generation != self._generation:
            return
        self._update_selection()
        if result.entries is not None:
            self._show_disk(request, result.entries)
        elif result.listing is not None and result.tree is not None:
            self._show_archive(request, result.listing, result.tree)
        elif result.error is not None:
            self._show_error(request, result.error)
        elif result.os_error:
            self._set_notice(f"{escape_text(request.path)}: {result.os_error}")
            self._fall_back(request)
        elif result.other_file:
            if request.activated is not None and not self.in_archive:
                self._opener(request.activated)
            else:
                self._set_notice(
                    self.tr("{path} is not an archive.").format(path=escape_text(request.path))
                )
                self._fall_back(request)
        self.listing_finished.emit()

    def _fall_back(self, request: _Request) -> None:
        """If the very first open failed, show the folder it was in."""
        parent = os.path.dirname(request.path)
        if not self.cwd and not self.in_archive and parent != request.path:
            self.open_path(parent)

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
        self.folder = self.tree.root
        self.cwd, self._disk = request.path, entries
        if not request.select:  # after "up" or closing, an old notice may stay
            self._set_notice("")
        self._apply_mode()
        self._show_folder(request.select)
        self.view.setFocus()

    def _show_archive(self, request: _Request, listing: ArchiveListing, tree: ArchiveTree) -> None:
        self.archive, self.listing, self.tree = request.path, listing, tree
        if not self.cwd:
            self.cwd = os.path.dirname(request.path)
        self.folder = tree.root
        self._back.clear()
        self._forward.clear()
        warnings = [escape_text(w) for w in listing.warnings[:_MAX_WARNINGS_SHOWN]]
        hidden = len(listing.warnings) - len(warnings)
        if hidden > 0:
            warnings.append(self.tr("…and {count} more warnings").format(count=hidden))
        if request.inner:
            found = tree.find(request.inner)
            if found is None:
                warnings.append(self._no_folder(request.inner))
            else:
                self.folder = found
        self._set_notice("\n".join(warnings))
        self._apply_mode()
        self._show_folder()
        self.view.setFocus()

    def _show_error(self, request: _Request, error: ArchiveError) -> None:
        if error.kind in (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD):
            self._ask_password(request, error.kind is ErrorKind.WRONG_PASSWORD)
            return
        messages = {
            ErrorKind.ENGINE_MISSING: self.tr(
                "The rar engine was not found. Install RARLAB's rar to open archives."
            ),
            ErrorKind.BAD_ARCHIVE: self.tr("The file is damaged or is not a supported archive."),
            ErrorKind.OPEN: self.tr("The file could not be opened."),
            ErrorKind.READ: self.tr("The file could not be read."),
            ErrorKind.CHECKSUM: self.tr("A checksum did not match. The archive is damaged."),
            ErrorKind.MEMORY: self.tr("There was not enough memory."),
            ErrorKind.LIMIT: self.tr("The archive exceeds a safety limit."),
            ErrorKind.CANCELLED: self.tr("The operation was cancelled."),
        }
        message = messages.get(
            error.kind,
            self.tr("The archive could not be listed ({kind}).").format(kind=error.kind.name),
        )
        text = f"{escape_text(os.path.basename(request.path))}: {message}"
        if error.detail:
            text += "\n" + escape_text(error.detail[:500])
        self._set_notice(text)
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
                self.open_path(request.path, inner=request.inner, password=password)
            else:
                self._fall_back(request)

        dialog.finished.connect(finished)
        dialog.open()

    def _set_notice(self, text: str) -> None:
        self.notice_label.setText(text)
        self.notice.setVisible(bool(text))

    def _no_folder(self, path: str) -> str:
        return self.tr("No such folder: {path}").format(path=escape_text(path))

    def _choose_archive(self) -> None:
        dialog = QFileDialog(self, self.tr("Open archive"))
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilters([self.tr("RAR archives (*.rar)"), self.tr("All files (*)")])
        dialog.fileSelected.connect(lambda name: self.open_path(name))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                event.acceptProposedAction()
                self.open_path(url.toLocalFile())
                return

    # Navigation

    def navigate(self, folder: Folder) -> None:
        """Go to a folder inside the open archive."""
        if folder is not self.folder:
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

    def address_text(self) -> str:
        if not self.in_archive:
            return escape_text(self.cwd)
        inner = self.folder.path
        return escape_text(f"{self.archive}/{inner}" if inner else self.archive)

    def _address_entered(self) -> None:
        text = self.address.text()
        if text == self.address_text():
            self.view.setFocus()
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
            self.view.setFocus()

    def _apply_mode(self) -> None:
        inside = self.in_archive
        for column in (PACKED, CHECKSUM):
            self.view.setColumnHidden(column, not inside)
        self.find_action.setEnabled(inside)
        self.info_action.setEnabled(inside)
        self.search.setEnabled(inside)
        title = f"{escape_text(os.path.basename(self.archive))} - {APP_NAME}"
        self.setWindowTitle(title if inside else APP_NAME)

    def _visible_disk(self) -> list[DiskEntry]:
        if self.hidden_action.isChecked():
            return self._disk
        return [e for e in self._disk if not e.hidden]

    def _toggle_hidden(self) -> None:
        if not self.in_archive and self.cwd:
            self._show_folder()

    def _show_folder(self, select: str = "") -> None:
        self._search_timer.stop()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.address.setText(self.address_text())
        if self.in_archive:
            self.model.set_nodes(self.folder.children, parent_row=True)
        else:
            has_parent = os.path.dirname(self.cwd) != self.cwd
            self.model.set_nodes(self._visible_disk(), parent_row=has_parent)
        self._select_first()
        if select:
            self._select(select)
        self._update_actions()
        self._update_status()

    def _select(self, name: str) -> None:
        row = self.model.row_of(name)
        if row >= 0:
            self.view.selectRow(row)
            self.view.scrollTo(self.model.index(row, 0))

    def _select_first(self) -> None:
        """Put the cursor on the first real row, or on ".." if there is none."""
        rows = self.model.rowCount()
        if rows:
            row = min(self.model.offset, rows - 1)
            self.view.selectionModel().setCurrentIndex(
                self.model.index(row, 0), QItemSelectionModel.SelectionFlag.NoUpdate
            )
        self.view.scrollToTop()

    def run_search(self) -> None:
        self._search_timer.stop()
        if not self.in_archive:
            return
        needle = self.search.text().casefold()
        if not needle:
            self._show_folder()
            return
        hits: list[Node] = [n for n in self.tree.walk() if needle in n.name.casefold()]
        self.model.set_nodes(hits, show_path=True)
        self._select_first()
        self._update_status()
        self.status.setText(self.tr("{count} matches").format(count=len(hits)))

    def _update_actions(self) -> None:
        self.back_action.setEnabled(bool(self._back))
        self.forward_action.setEnabled(bool(self._forward))
        self.up_action.setEnabled(self.in_archive or os.path.dirname(self.cwd) != self.cwd)

    def _update_status(self) -> None:
        nodes = self.model.rows
        files = [n for n in nodes if not n.is_dir]
        self.totals.setText(
            self.tr("{files} files, {size} | {folders} folders").format(
                files=len(files),
                size=format_size(sum(n.size for n in files)),
                folders=len(nodes) - len(files),
            )
        )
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
        self.status.setText(
            self.tr("{count} selected, {size}").format(count=count, size=format_size(size))
            if count
            else ""
        )

    # Dialogs

    def show_info(self) -> None:
        listing, tree = self.listing, self.tree
        if listing is None:
            return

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
        dialog = QDialog(self)
        dialog.setWindowTitle(self.tr("Archive information"))
        form = QFormLayout(dialog)
        for label, value in rows:
            text = QLabel(value)
            text.setTextFormat(Qt.TextFormat.PlainText)
            form.addRow(label + ":", text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        self.info_dialog = dialog
        dialog.open()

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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        self.about_dialog = dialog
        dialog.open()
