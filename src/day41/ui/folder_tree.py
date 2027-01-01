"""The folder tree pane: folders on disk, or the folders of the open archive.

A branch is filled when it is first opened. Disk folders are listed in threads of
their own, never on the GUI thread, so a hung mount only leaves its branch empty.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Hashable
from typing import TYPE_CHECKING

from PySide6.QtCore import QModelIndex, QObject, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeView

from day41.core.tree import ArchiveTree, Folder
from day41.ui.entry_model import escape_text

if TYPE_CHECKING:
    from day41.ui.main_window import Lister, MainWindow

_KEY = Qt.ItemDataRole.UserRole


class _Listed(QObject):
    done = Signal(str, object)


def _list(lister: Lister, path: str, listed: _Listed) -> None:
    try:
        names = [entry.name for entry in lister(path) if entry.is_dir]
    except OSError:
        names = []
    listed.done.emit(path, names)


class FolderTree(QTreeView):
    """``chosen`` carries a disk path or a ``Folder`` of the open archive."""

    chosen = Signal(object)

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        self.folders = QStandardItemModel(self)
        self.setModel(self.folders)
        self.setHeaderHidden(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setUniformRowHeights(True)
        # A deep folder is scrolled to, not squeezed until its name is gone.
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        # What each row stands for. Names may hold bytes Qt cannot carry, so an
        # item only stores the index.
        self._keys: list[str | Folder] = []
        self._archive_tree: ArchiveTree | None = None  # None: showing the disk
        self._disk: dict[str, list[str]] = {}  # folder -> all its folders
        self._pending: set[str] = set()
        self._listed = _Listed()
        self._listed.done.connect(self._on_listed, Qt.ConnectionType.QueuedConnection)
        self.expanded.connect(self._on_expanded)
        self.clicked.connect(self._choose)
        self.activated.connect(self._choose)

    def _cwd(self) -> str:
        """The folder in the list, without the slash a typed path may end with."""
        return os.path.normpath(self._window.cwd)

    def clear(self) -> None:
        self.folders.clear()
        self._keys = []
        self._archive_tree = None
        self._disk = {}

    def follow(self) -> None:
        """Show, open and mark the folder the list is showing."""
        window = self._window
        if window.in_archive:
            self._follow_archive()
        elif window.cwd:
            self._follow_disk()

    def _key(self, item: QStandardItem) -> str | Folder | None:
        number = item.data(_KEY)
        return None if number is None else self._keys[number]

    def _item(self, key: str | Folder, name: str, more: bool) -> QStandardItem:
        item = QStandardItem(escape_text(name))
        item.setData(len(self._keys), _KEY)
        item.setEditable(False)
        item.setDragEnabled(False)
        self._keys.append(key)
        if more:  # a placeholder, so the branch can be opened
            placeholder = QStandardItem()
            placeholder.setEnabled(False)
            item.appendRow(placeholder)
        return item

    def _fill(
        self, parent: QStandardItem, wanted: list[tuple[str | Folder, str, bool]]
    ) -> dict[Hashable, QStandardItem]:
        """Make the children match ``wanted``, keeping the ones already open."""
        wanted.sort(key=lambda row: (row[1].casefold(), row[1]))
        keep = {key for key, _, _ in wanted}
        for row in reversed(range(parent.rowCount())):
            if self._key(parent.child(row)) not in keep:
                parent.removeRow(row)
        found: dict[Hashable, QStandardItem] = {}
        for row, (key, name, more) in enumerate(wanted):
            child = parent.child(row)
            if child is None or self._key(child) != key:
                child = self._item(key, name, more)
                # As a list: PySide gives up ownership of the item only then.
                parent.insertRow(row, [child])
            found[key] = child
        return found

    def _mark(self, item: QStandardItem) -> None:
        self.setCurrentIndex(item.index())
        self.setExpanded(item.index(), True)
        self.scrollTo(item.index())

    def _top(self, key: str | Folder, name: str) -> QStandardItem:
        item = self.folders.item(0)
        if item is None:
            item = self._item(key, name, False)
            self.folders.appendRow(item)
        return item

    # Disk

    def _fill_disk(self, item: QStandardItem, path: str) -> dict[Hashable, QStandardItem]:
        hidden = self._window.hidden_action.isChecked()
        names = {n for n in self._disk.get(path, []) if hidden or not n.startswith(".")}
        # The way to the folder in the list is shown, even through a hidden folder.
        below = os.path.join(path, "")
        cwd = self._cwd()
        if cwd.startswith(below) and cwd != path:
            names.add(cwd[len(below) :].split("/")[0])
        return self._fill(item, [(os.path.join(path, n), n, True) for n in names])

    def _follow_disk(self) -> None:
        if self._archive_tree is not None:
            self.clear()
        cwd = self._cwd()
        # Just listed by the window, so there is nothing to read again.
        self._disk[cwd] = [e.name for e in self._window._disk if e.is_dir]
        item, path = self._top("/", "/"), "/"
        for part in (p for p in cwd.split("/") if p):
            below = os.path.join(path, part)
            child = self._fill_disk(item, path).get(below)
            if child is None:  # a path such as //server
                break
            self.setExpanded(item.index(), True)  # lists it, if it is not listed yet
            item, path = child, below
        else:
            self._fill_disk(item, path)
        self._mark(item)

    def _load(self, path: str) -> None:
        if path in self._pending:
            return
        self._pending.add(path)
        threading.Thread(
            target=_list,
            args=(self._window._lister, path, self._listed),
            daemon=True,  # a hung mount must not stop the application from quitting
        ).start()

    def _on_listed(self, path: str, names: list[str]) -> None:
        self._pending.discard(path)
        if self._archive_tree is not None or path == self._cwd():
            return  # no longer the disk, or the window's own listing is newer
        item: QStandardItem | None = self.folders.item(0)
        walked = "/"
        for part in (p for p in path.split("/") if p):
            walked = os.path.join(walked, part)
            item = self._child(item, walked)
        if item is not None:
            self._disk[path] = names
            self._fill_disk(item, path)
            if self._cwd().startswith(os.path.join(path, "")):
                self.scrollTo(self.currentIndex())  # siblings above pushed it down

    def _child(self, item: QStandardItem | None, key: str) -> QStandardItem | None:
        if item is not None:
            for row in range(item.rowCount()):
                if self._key(item.child(row)) == key:
                    return item.child(row)
        return None

    # Archive

    def _fill_archive(self, item: QStandardItem, folder: Folder) -> dict[Hashable, QStandardItem]:
        return self._fill(
            item,
            [
                (child, child.name, any(c.is_dir for c in child.children))
                for child in folder.children
                if isinstance(child, Folder)
            ],
        )

    def _follow_archive(self) -> None:
        window = self._window
        if window.tree is not self._archive_tree:  # another archive, or read again
            self.clear()
            self._archive_tree = window.tree
            root = self._top(window.tree.root, os.path.basename(window.archive))
            self._fill_archive(root, window.tree.root)
        chain = [window.folder]
        while chain[-1].parent is not None:
            chain.append(chain[-1].parent)
        chain.pop()  # the root
        item, folder = self.folders.item(0), window.tree.root
        for below in reversed(chain):
            child = self._fill_archive(item, folder).get(below)
            if child is None:
                break
            self.setExpanded(item.index(), True)
            item, folder = child, below
        self._mark(item)

    # Both

    def _on_expanded(self, index: QModelIndex) -> None:
        item = self.folders.itemFromIndex(index)
        key = self._key(item)
        if isinstance(key, Folder):
            self._fill_archive(item, key)
        elif key is not None and key != self._cwd():
            self._load(key)  # again each time, so a reopened branch is up to date

    def _choose(self, index: QModelIndex) -> None:
        key = self._key(self.folders.itemFromIndex(index))
        if key is not None:
            self.chosen.emit(key)
