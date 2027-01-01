"""Ctrl+C, Ctrl+V, "Copy full names" and dragging out, to and from file managers.

Files copied or dragged out of an archive are first extracted into a private
folder, which lives until Day 41 is closed. Pasting onto the disk never replaces anything.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEventLoop, QMimeData, Qt, QTimer, QUrl
from PySide6.QtWidgets import QApplication

from day41.backends.base import Capability
from day41.backends.shared.files import rename_new
from day41.core.disk import DiskEntry
from day41.core.operations import (
    ConflictCallback,
    ExtractOptions,
    JobControl,
    Overwrite,
    PathMode,
    ProgressCallback,
    Report,
)
from day41.core.tree import Node
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Outcome, Task

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

_GNOME = "x-special/gnome-copied-files"
_OURS = f"application/x-day41-{os.getpid()}"
# A drag extracts before it starts, while the user waits with the button held.
DRAG_LIMIT = 256 * 1024**2


def file_data(paths: list[Path]) -> QMimeData:
    """The formats that file managers read. Text editors get the names."""
    urls = [QUrl.fromLocalFile(str(path)) for path in paths]
    data = QMimeData()
    data.setUrls(urls)
    encoded = b"\n".join(bytes(url.toEncoded().data()) for url in urls)
    data.setData(_GNOME, b"copy\n" + encoded)
    data.setData(_OURS, b"1")
    data.setText("\n".join(escape_text(path.name) for path in paths))
    return data


def _free(folder: Path, name: str) -> Path:
    stem, suffix = os.path.splitext(name)
    target = folder / name
    for number in count(1):
        if not os.path.lexists(target):
            break
        target = folder / f"{stem}({number}){suffix}"
    return target


def paste_into(folder: Path, sources: list[Path]) -> list[str]:
    """Blocking. Copy, never replacing. Returns what could not be copied.

    Each item is copied under a temporary name first, so that a failure leaves
    nothing half done.
    """
    failed = []
    for source in sources:
        try:
            real = os.path.realpath(source)
            if not source.is_symlink() and Path(os.path.realpath(folder)).is_relative_to(real):
                raise OSError("a folder cannot be copied into itself")
            stage = Path(tempfile.mkdtemp(prefix=".day41-", dir=folder))
            try:
                part = stage / source.name
                if source.is_dir() and not source.is_symlink():
                    shutil.copytree(source, part, symlinks=True)
                else:
                    shutil.copy2(source, part, follow_symlinks=False)
                rename_new(part, _free(folder, source.name))
            finally:
                shutil.rmtree(stage, ignore_errors=True)
        except (OSError, shutil.Error):
            failed.append(str(source))
    return failed


class Clipboard:
    def __init__(self, window: MainWindow) -> None:
        self.w = window
        self._dragging = False

    def copy(self) -> None:
        w = self.w
        nodes = w._selected()
        if not nodes:
            return
        if not w.in_archive:
            paths = [Path(n.path) for n in nodes if isinstance(n, DiskEntry)]
            QApplication.clipboard().setMimeData(file_data(paths))
            return
        if w.jobs.busy or not w.can() & Capability.EXTRACT:
            return

        def ready(found: list[Path]) -> None:
            QApplication.clipboard().setMimeData(file_data(found))
            w.status.setText(w.tr("{count} copied to the clipboard").format(count=len(found)))

        self._extract([n for n in nodes if isinstance(n, Node)], ready)

    def _extract(
        self, nodes: list[Node], then: Callable[[list[Path]], None], whole: bool = False
    ) -> None:
        """Extract into a fresh private folder. ``then`` hears nothing after a failure.

        With ``whole``, problems with single files count as a failure too.
        """
        w = self.w
        archive, base = Path(w.archive), w.folder.path
        entries = w._stored_paths(nodes)
        encoding = w.encoding_of(archive)
        made: list[Path] = []

        def run(
            password: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            folder = w.temp.new_folder()
            made[:] = [folder]
            options = ExtractOptions(
                archive,
                folder,
                entries,
                Overwrite.REPLACE,
                password=password,
                path_mode=PathMode.RELATIVE,
                base=base,
                name_encoding=encoding,
            )
            return w._backend.extract(options, progress, control, on_conflict)

        def done(outcome: Outcome) -> None:
            if outcome.cancelled or outcome.errors or (whole and not outcome.ok) or not made:
                return
            found = sorted(made[0].iterdir())
            if found:
                then(found)

        title = w.tr("Copying from {name}").format(name=archive.name)
        w._start_reading("copy", [Task(title, archive.name, run, target=archive)], entries, done)

    def drag_from_archive(self) -> list[Path]:
        """Extract the selection before a drag: the files must exist when it starts.

        Blocks, with the event loop running. Empty if there is nothing to drag.
        """
        w = self.w
        nodes = [n for n in w._selected() if isinstance(n, Node)]
        # Moving the mouse during the wait asks for another drag.
        if self._dragging or not nodes or w.jobs.busy or not w.can() & Capability.EXTRACT:
            return []
        if w.listing is None or w.listing.damaged:
            w.status.setText(w.tr("To take files out, press Ctrl+C and paste them."))
            return []
        if sum(n.size for n in nodes) > DRAG_LIMIT:
            w.status.setText(w.tr("Too much to drag: extract it with Extract To instead."))
            return []
        made: list[Path] = []
        loop = QEventLoop()
        watch = QTimer()

        def look() -> None:
            # Not only the callback: a cancelled password prompt never calls it.
            if not w.jobs.busy and w.password_dialog is None:
                loop.quit()

        watch.timeout.connect(look)
        self._dragging = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._extract(nodes, made.extend, whole=True)
            watch.start(20)
            loop.exec()
        finally:
            watch.stop()
            QApplication.restoreOverrideCursor()
            self._dragging = False
        return made

    def copy_names(self) -> None:
        w = self.w
        names = []
        for node in w._selected():
            path = node.path if isinstance(node, DiskEntry) else f"{w.archive}/{node.path}"
            # Escaped: a newline in a name must not become a command in a terminal.
            names.append(escape_text(path))
        if names:
            QApplication.clipboard().setText("\n".join(names))

    def paste(self) -> None:
        w = self.w
        data = QApplication.clipboard().mimeData()
        if data is None:
            return
        sources = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()]
        if not sources:
            return
        if w.in_archive:
            locked = w.listing is not None and w.listing.locked
            if w.can() & Capability.UPDATE and not locked:
                w.flows.paste_into_archive(sources, w.folder.path)
            return
        if not w.cwd:
            return
        folder = Path(w.cwd)

        def done(failed: object) -> None:
            if failed:
                problem = w.tr("Some items could not be pasted.")
                details = "\n".join(map(escape_text, failed)) if isinstance(failed, list) else ""
                w._tell(w.tr("Paste"), problem, details)
            w._relist()

        w.background.run(lambda: paste_into(folder, sources), done)


def release() -> None:
    """Before the program ends: PySide crashes if our own clipboard object outlives it."""
    board = QApplication.clipboard()
    data = board.mimeData()
    if data is not None and data.hasFormat(_OURS):
        board.setText(board.text())
