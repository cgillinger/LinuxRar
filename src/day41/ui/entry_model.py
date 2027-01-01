"""Table model showing one disk folder, archive folder or set of search hits."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any, cast

from PySide6.QtCore import (
    QAbstractTableModel,
    QCoreApplication,
    QDateTime,
    QLocale,
    QMimeDatabase,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    Qt,
    Signal,
)
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QTableView

from day41.core.disk import DiskEntry
from day41.core.settings import COLUMNS, SettingsStore
from day41.core.tree import Node

NAME, SIZE, PACKED, TYPE, MODIFIED, CHECKSUM = range(6)
Row = Node | DiskEntry
COLUMN_KEYS = ("name", *COLUMNS)
DEFAULT_WIDTHS = (340, 90, 90, 180, 150, 90)
ARCHIVE_ONLY = (PACKED, CHECKSUM)
EXACT_WIDTH = 130  # whole numbers are longer than "1.5 GiB"
Index = QModelIndex | QPersistentModelIndex

# C0/C1 controls, bidi controls, line/paragraph separators, lone surrogates.
_UNSAFE = re.compile(
    "[\\x00-\\x1f\\x7f-\\x9f\\u061c\\u200e\\u200f\\u2028-\\u202e\\u2066-\\u2069\\ud800-\\udfff]"
)


def escape_text(text: str) -> str:
    """Make characters that could disguise a name visible."""
    return _UNSAFE.sub(lambda m: f"\\u{ord(m[0]):04x}", text)


def format_size(size: int) -> str:
    return QLocale().formattedDataSize(size)


def format_bytes(size: int) -> str:
    """Every byte, grouped as the locale writes numbers."""
    return QLocale().toString(size)


def format_time(mtime_ns: int | None) -> str:
    if mtime_ns is None:
        return ""
    seconds = mtime_ns // 1_000_000_000
    if not -(10**11) < seconds < 10**11:
        return "?"
    moment = QDateTime.fromSecsSinceEpoch(seconds)
    return QLocale().toString(moment, QLocale.FormatType.ShortFormat)


def _mtime(row: Row) -> int | None:
    if isinstance(row, DiskEntry):
        return row.mtime_ns
    return None if row.entry is None else row.entry.mtime_ns


def _crc(row: Row) -> str:
    if isinstance(row, DiskEntry) or row.entry is None:
        return ""
    return row.entry.crc or ""


def _packed(row: Row) -> int | None:
    return None if isinstance(row, DiskEntry) else row.packed


_types: dict[str, str] = {}


def type_name(row: Row) -> str:
    """Description from the extension alone; the file is never touched."""
    if row.is_dir:
        return QCoreApplication.translate("EntryModel", "Folder")
    _, dot, extension = row.name.rpartition(".")
    extension = extension.lower() if dot else ""
    found = _types.get(extension)
    if found is None:
        matches = QMimeDatabase().mimeTypesForFileName(f"x.{extension}") if extension else []
        found = matches[0].comment() if matches else ""
        found = found or QCoreApplication.translate("EntryModel", "File")
        _types[extension] = found
    return found


def _keys(column: int, show_path: bool) -> Callable[[Row], Any]:
    if column == SIZE:
        return lambda n: n.size
    if column == PACKED:
        return lambda n: -1 if _packed(n) is None else _packed(n)
    if column == TYPE:
        return lambda n: type_name(n).casefold()
    if column == MODIFIED:
        return lambda n: float("-inf") if _mtime(n) is None else _mtime(n)
    if column == CHECKSUM:
        return _crc
    if show_path:
        return lambda n: n.path.casefold()
    return lambda n: n.name.casefold()


def theme_icon(name: str, fallback: QStyle.StandardPixmap) -> QIcon:
    return QIcon.fromTheme(name, QApplication.style().standardIcon(fallback))


class EntryModel(QAbstractTableModel):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._nodes: list[Row] = []
        self._show_path = False
        self.offset = 0  # 1 when the ".." row is shown
        self._size = format_size
        self._column = NAME
        self._order = Qt.SortOrder.AscendingOrder
        self._folder_icon = theme_icon("folder", QStyle.StandardPixmap.SP_DirIcon)
        self._file_icon = theme_icon("text-x-generic", QStyle.StandardPixmap.SP_FileIcon)
        self._headers = [
            self.tr("Name"),
            self.tr("Size"),
            self.tr("Packed"),
            self.tr("Type"),
            self.tr("Modified"),
            self.tr("Checksum"),
        ]

    def set_nodes(
        self, nodes: Sequence[Row], show_path: bool = False, parent_row: bool = False
    ) -> None:
        self.beginResetModel()
        self._nodes = list(nodes)
        self._show_path = show_path
        self.offset = int(parent_row)
        self._sort_nodes()
        self.endResetModel()

    @property
    def exact_sizes(self) -> bool:
        return self._size is format_bytes

    def set_exact_sizes(self, exact: bool) -> None:
        self._size = format_bytes if exact else format_size
        if self.rowCount():
            last = self.index(self.rowCount() - 1, PACKED)
            self.dataChanged.emit(self.index(0, SIZE), last)

    @property
    def rows(self) -> Sequence[Row]:
        """Everything shown except the ".." row. Do not modify."""
        return self._nodes

    def node(self, row: int) -> Row | None:
        """None for the ".." row."""
        return None if row < self.offset else self._nodes[row - self.offset]

    def row_of(self, name: str) -> int:
        """By name, or by path where paths are shown (files of an archive)."""
        for row, node in enumerate(self._nodes):
            if (node.path if self._show_path else node.name) == name:
                return row + self.offset
        return -1

    def rowCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._nodes) + self.offset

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
        node = self.node(index.row())
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if node is None:
                return ".." if column == NAME else ""
            if column == NAME:
                name = escape_text(node.path if self._show_path else node.name)
                encrypted = not isinstance(node, DiskEntry) and node.entry is not None
                return name + "*" if encrypted and node.entry.encrypted else name  # type: ignore[union-attr]
            if column == SIZE:
                return "" if node.is_dir and isinstance(node, DiskEntry) else self._size(node.size)
            if column == PACKED:
                packed = _packed(node)
                return "" if packed is None else self._size(packed)
            if column == TYPE:
                return type_name(node)
            if column == MODIFIED:
                return format_time(_mtime(node))
            return escape_text(_crc(node))
        if role == Qt.ItemDataRole.DecorationRole and column == NAME:
            return self._folder_icon if node is None or node.is_dir else self._file_icon
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (SIZE, PACKED):
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self._column, self._order = column, order
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        kept = [(self.node(i.row()), i.column()) for i in old]
        self._sort_nodes()
        if old:
            rows = {id(node): row + self.offset for row, node in enumerate(self._nodes)}
            self.changePersistentIndexList(
                old, [self.index(rows.get(id(node), 0), col) for node, col in kept]
            )
        self.layoutChanged.emit()

    def _sort_nodes(self) -> None:
        if not 0 <= self._column < len(self._headers):
            return
        key = _keys(self._column, self._show_path)
        reverse = self._order == Qt.SortOrder.DescendingOrder
        folders = [n for n in self._nodes if n.is_dir]
        files = [n for n in self._nodes if not n.is_dir]
        folders.sort(key=key, reverse=reverse)
        files.sort(key=key, reverse=reverse)
        self._nodes = folders + files


class ColumnChoice(QObject):
    """Which columns the list shows: chosen from the header's right-click menu.

    A column is visible if the mode allows it (Packed and Checksum belong to
    archives) and the user has not hidden it. Name cannot be hidden.
    """

    save_failed = Signal()

    def __init__(self, view: QTableView, model: EntryModel) -> None:
        super().__init__(view)
        self._view = view
        self._model = model
        self._in_archive = False
        self._hidden = set(cast("list[str]", SettingsStore().load()["columns"]))
        self.menu: QMenu | None = None
        header = view.horizontalHeader()
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._open_menu)
        self._set_widths()

    def apply(self, in_archive: bool) -> None:
        self._in_archive = in_archive
        for column, key in enumerate(COLUMN_KEYS):
            allowed = in_archive or column not in ARCHIVE_ONLY
            self._view.setColumnHidden(column, not allowed or key in self._hidden)

    def set_shown(self, column: int, shown: bool) -> None:
        if column == NAME:
            return
        if shown:
            self._hidden.discard(COLUMN_KEYS[column])
        else:
            self._hidden.add(COLUMN_KEYS[column])
        self.apply(self._in_archive)
        self._save()

    def reset(self) -> None:
        self._hidden.clear()
        self.apply(self._in_archive)
        self._set_widths()
        self._save()

    def _set_widths(self) -> None:
        header = self._view.horizontalHeader()
        for column, width in enumerate(DEFAULT_WIDTHS):
            if self._model.exact_sizes and column in (SIZE, PACKED):
                width = max(width, EXACT_WIDTH)
            header.resizeSection(column, width)

    def _save(self) -> None:
        try:
            SettingsStore().save({"columns": [k for k in COLUMNS if k in self._hidden]})
        except OSError:
            self.save_failed.emit()

    def build_menu(self) -> QMenu:
        menu = QMenu(self._view)
        for column, key in enumerate(COLUMN_KEYS):
            action = menu.addAction(self._model.headerData(column, Qt.Orientation.Horizontal))
            action.setCheckable(True)
            action.setChecked(key not in self._hidden)
            action.setEnabled(column != NAME and (self._in_archive or column not in ARCHIVE_ONLY))
            action.toggled.connect(lambda shown, c=column: self.set_shown(c, shown))
        menu.addSeparator()
        menu.addAction(self.tr("Reset columns")).triggered.connect(lambda _=False: self.reset())
        return menu

    def _open_menu(self, position: QPoint) -> None:
        self.menu = self.build_menu()
        self.menu.popup(self._view.horizontalHeader().mapToGlobal(position))
