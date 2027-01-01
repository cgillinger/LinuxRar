"""Finding the way: folder tree, disk list, root and address list, as in WinRAR."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, Qt
from PySide6.QtGui import QAction, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QListWidget, QMenu, QSplitter

from day41.core.settings import ADDRESS_LENGTH, ADDRESSES, SettingsStore
from day41.core.tree import Folder
from day41.ui.entry_model import escape_text
from day41.ui.folder_tree import FolderTree

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

# Where removable and hand-mounted volumes are.
_VOLUMES = ("/run/media", "/media", "/mnt")
# Elsewhere, only disks and network shares, and none of the system's own.
_SYSTEM = ("/boot", "/dev", "/proc", "/run", "/snap", "/sys", "/tmp", "/var")  # noqa: S108
_NETWORK = {"nfs", "nfs4", "cifs", "smb3", "fuse.sshfs", "fuseblk"}
_PSEUDO = {"autofs", "cgroup", "cgroup2", "overlay", "proc", "squashfs", "sysfs", "tmpfs"}


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), field)


def _under(path: str, folders: tuple[str, ...]) -> bool:
    return any(path == f or path.startswith(f + "/") for f in folders)


def mounted_volumes(mountinfo: str) -> list[str]:
    """Mount points worth offering, from the text of ``/proc/self/mountinfo``."""
    found: set[str] = set()
    for line in mountinfo.split("\n"):
        left, _, right = line.partition(" - ")
        before, after = left.split(" "), right.split(" ")
        if len(before) < 5 or len(after) < 2:
            continue
        point, kind, source = _unescape(before[4]), after[0], after[1]
        if _under(point, ("/run/media",)):
            wanted = kind != "autofs"
        elif kind in _PSEUDO:
            wanted = False
        elif _under(point, _VOLUMES):
            wanted = True
        else:
            wanted = (source.startswith("/dev/") or kind in _NETWORK) and not _under(point, _SYSTEM)
        if wanted and point != "/":
            found.add(point)
    return sorted(found)


def _merged(*lists: list[str]) -> list[str]:
    """Newest first, each address once, no more than are kept."""
    together = dict.fromkeys(address for found in lists for address in found)
    return list(together)[:ADDRESSES]


class _AddressList(QListWidget):
    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)


class Navigation(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        self.tree = FolderTree(window)
        self.tree.hide()
        self.tree.chosen.connect(self._go)
        self.tree_action = QAction(self.tr("Folder &tree"), window)
        self.tree_action.setCheckable(True)
        self.tree_action.setShortcut(QKeySequence("Ctrl+T"))
        self.disk_action = QAction(self.tr("&Disk list"), window)
        self.disk_action.setShortcut(QKeySequence("Ctrl+D"))
        self.disk_action.triggered.connect(lambda _=False: self.show_disks())
        self.root_action = QAction(self.tr("Go to &root"), window)
        self.root_action.setShortcut(QKeySequence("Ctrl+\\"))
        self.root_action.triggered.connect(lambda _=False: self.go_root())
        address_action = QAction(self.tr("Address list"), window)
        address_action.setShortcut(QKeySequence("F4"))
        address_action.triggered.connect(lambda _=False: self.show_addresses())
        window.addAction(address_action)  # in no menu
        self.disk_menu: QMenu | None = None
        self.address_list = _AddressList(window)
        self.address_list.setWindowFlag(Qt.WindowType.Popup)
        self.address_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.address_list.itemActivated.connect(lambda _: self._open_address())
        self.address_list.itemClicked.connect(lambda _: self._open_address())
        self._offered: list[str] = []
        self._visited: list[str] = []  # in this run, newest first

    def attach(self, splitter: QSplitter) -> None:
        """Put the tree left of the list, shown if it was the last time."""
        splitter.insertWidget(0, self.tree)
        splitter.setStretchFactor(0, 1)
        hidden = self._window.hidden_action
        for menu in hidden.associatedObjects():
            if isinstance(menu, QMenu):  # Options
                menu.insertAction(hidden, self.tree_action)
        self.tree_action.toggled.connect(self._show_tree)
        self.tree_action.setChecked(bool(SettingsStore().load()["folder_tree"]))
        # Only the user's own choice is stored.
        self.tree_action.triggered.connect(self._save_tree)
        self._window.hidden_action.toggled.connect(lambda _: self._refilter())

    def folder_shown(self) -> None:
        """The list shows another folder, or the same one read again."""
        window = self._window
        # Never the folder inside an archive: with encrypted headers it is a secret.
        address = window.archive or window.cwd
        if address and len(address) <= ADDRESS_LENGTH:
            self._visited = _merged([address], self._visited)
        if self.tree_action.isChecked():
            self.tree.follow()

    def _show_tree(self, shown: bool) -> None:
        self.tree.setVisible(shown)
        if shown:
            self.tree.follow()

    def _save_tree(self, shown: bool) -> None:
        try:
            SettingsStore().save({"folder_tree": shown})
        except OSError:
            window = self._window
            window._tell(window.tr("Settings"), window.tr("The settings could not be saved."))

    def _refilter(self) -> None:
        """Hidden folders were switched on or off."""
        if not self._window.in_archive:
            self.tree.clear()
            if self.tree_action.isChecked():
                self.tree.follow()

    def _go(self, place: str | Folder) -> None:
        if isinstance(place, Folder):
            self._window.navigate(place)
        else:
            self._window.open_path(place)

    def go_root(self) -> None:
        window = self._window
        self._go(window.tree.root if window.in_archive else "/")
        window.view.setFocus()

    def _below_address(self) -> QPoint:
        address = self._window.address
        return address.mapToGlobal(QPoint(0, address.height()))

    def places(self) -> list[str]:
        try:
            mountinfo = os.fsdecode(Path("/proc/self/mountinfo").read_bytes())
        except OSError:
            mountinfo = ""
        # Nothing is asked of the volumes themselves: one that hangs would hang us.
        return list(dict.fromkeys([os.path.expanduser("~"), "/", *mounted_volumes(mountinfo)]))

    def show_disks(self) -> None:
        if self.disk_menu is not None:
            self.disk_menu.deleteLater()
        self.disk_menu = QMenu(self._window)
        for path in self.places():
            action = self.disk_menu.addAction(escape_text(path).replace("&", "&&"))
            action.triggered.connect(lambda _=False, p=path: self._window.open_path(p))
        self.disk_menu.popup(self._below_address())

    def addresses(self) -> list[str]:
        stored = SettingsStore().load()["addresses"]
        return _merged(self._visited, stored if isinstance(stored, list) else [])

    def show_addresses(self) -> None:
        self._offered = self.addresses()
        if not self._offered:
            return
        popup = self.address_list
        popup.clear()
        popup.addItems([escape_text(a) for a in self._offered])
        popup.setCurrentRow(0)
        height = popup.sizeHintForRow(0) * popup.count() + 2 * popup.frameWidth()
        popup.resize(self._window.address.width(), height)
        popup.move(self._below_address())
        popup.show()
        popup.setFocus()

    def _open_address(self) -> None:
        popup = self.address_list
        row = popup.currentRow()
        if popup.isHidden() or row < 0:  # a click may be reported twice
            return
        popup.hide()
        window, path = self._window, self._offered[row]
        if path == window.archive:
            self._go(window.tree.root)  # no need to read it or ask for its password
        else:
            window.open_path(path)
        window.view.setFocus()

    def save(self) -> None:
        """When the window closes. What cannot be saved is lost without a question."""
        if not self._visited:
            return
        try:
            SettingsStore().save({"addresses": self.addresses()})
        except OSError:
            pass
