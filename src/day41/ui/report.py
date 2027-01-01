"""Tools → Generate report, and File → Print of the file list."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from day41.core import report
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.tree import Folder, Node
from day41.ui.dialogs import _plain
from day41.ui.entry_model import PACKED, SIZE, escape_text
from day41.ui.messages import PASSWORD_KINDS
from day41.ui.viewer import VIEW_LIMIT, Content, ViewerDialog

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


def selected_entries(nodes: Sequence[object]) -> list[ArchiveEntry]:
    """The stored entries of these rows; a folder brings everything below it."""
    found: dict[int, ArchiveEntry] = {}
    stack = [n for n in reversed(nodes) if isinstance(n, Node)]
    while stack:
        node = stack.pop()
        if node.entry is not None:
            found[id(node.entry)] = node.entry
        if isinstance(node, Folder):
            stack.extend(reversed(node.children))
    return list(found.values())


class ReportDialog(QDialog):
    def __init__(self, window: MainWindow, archives: list[Path]) -> None:
        super().__init__(window)
        self.w = window
        self.archives = archives  # on disk; empty when the open archive is meant
        self.listing: ArchiveListing | None = window.listing if window.in_archive else None
        self.archive = window.archive
        self.selected = selected_entries(window._selected()) if window.in_archive else []
        self.viewer: ViewerDialog | None = None
        self.file_dialog: QFileDialog | None = None
        self._cancel = threading.Event()
        self.setWindowTitle(self.tr("Generate report"))

        layout = QVBoxLayout(self)
        layout.addWidget(_plain(self.tr("Include:")))
        self.include = {
            name: QCheckBox(text)
            for name, text in (
                ("archive", self.tr("Archive name and path")),
                ("names", self.tr("File names")),
                ("sizes", self.tr("Sizes")),
                ("packed", self.tr("Packed sizes")),
                ("dates", self.tr("Dates")),
                ("checksums", self.tr("Checksums")),
                ("attributes", self.tr("Attributes")),
            )
        }
        for box in self.include.values():
            box.setChecked(True)
            layout.addWidget(box)
        self.selected_only = QCheckBox(self.tr("Selected files only"))
        self.selected_only.setEnabled(bool(self.selected))
        layout.addWidget(self.selected_only)
        layout.addWidget(_plain(self.tr("Format:")))
        self.as_text = QRadioButton(self.tr("Plain &text"))
        self.as_html = QRadioButton("&HTML")
        self.as_text.setChecked(True)
        layout.addWidget(self.as_text)
        layout.addWidget(self.as_html)
        self.status = _plain("")
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.save_button = QPushButton(self.tr("Save to &file…"))
        self.show_button = QPushButton(self.tr("&Show"))
        for button in (self.save_button, self.show_button):
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ActionRole)
        self.save_button.clicked.connect(lambda _=False: self._choose_file())
        self.show_button.clicked.connect(lambda _=False: self._generate(self._show))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.finished.connect(lambda _: self._cancel.set())

    @property
    def suffix(self) -> str:
        return "html" if self.as_html.isChecked() else "txt"

    def _choose_file(self) -> None:
        dialog = QFileDialog(self, self.tr("Save report"), self.w.cwd)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix(self.suffix)
        dialog.selectFile(f"report.{self.suffix}")
        dialog.fileSelected.connect(
            lambda name: self._generate(lambda title, text: self._save(Path(name), text))
        )
        self.file_dialog = dialog
        dialog.open()

    def _labels(self) -> report.Labels:
        return report.Labels(
            archive=self.tr("Archive: {path}"),
            name=self.tr("Name"),
            size=self.tr("Size"),
            packed=self.tr("Packed"),
            modified=self.tr("Modified"),
            checksum=self.tr("Checksum"),
            attributes=self.tr("Attributes"),
            total=self.tr("Total: {files} files, {folders} folders"),
            total_size=self.tr("{size} bytes"),
            total_packed=self.tr("{size} bytes packed"),
        )

    def _note(self, listing: ArchiveListing) -> str:
        if listing.damaged or listing.warnings:
            return self.tr("This list may be incomplete or wrong: the archive has problems.")
        return ""

    def _generate(self, then: Callable[[str, str], None]) -> None:
        """Hand the title and the finished report to ``then``, in the UI thread."""
        choice = report.Choice(**{name: box.isChecked() for name, box in self.include.items()})
        render = report.render_html if self.as_html.isChecked() else report.render_text
        title = self.tr("Report")
        labels = self._labels()
        if self.listing is not None:
            entries = self.selected if self.selected_only.isChecked() else self.listing.entries
            source = report.Source(self.archive, entries, self._note(self.listing))
            then(title, render(title, report.tables([source], choice, labels)))
            return
        reasons = {
            ErrorKind.ENGINE_MISSING: self.tr("the program that reads it is missing"),
            ErrorKind.TOOL_MISSING: self.tr("the program that reads it is missing"),
            **dict.fromkeys(PASSWORD_KINDS, self.tr("needs a password")),
        }
        unreadable = self.tr("could not be read")
        damaged = self.tr("This list may be incomplete or wrong: the archive has problems.")
        backend, cancel, archives = self.w._backend, self._cancel, list(self.archives)
        cancel.clear()

        def work() -> str:
            # In a worker: nothing here may touch a widget, and nothing is asked.
            sources = []
            for path in archives:
                if cancel.is_set():
                    break
                try:
                    listing = backend.list_archive(path, None)
                except ArchiveError as error:
                    why = reasons.get(error.kind, unreadable)
                    sources.append(report.Source(str(path), error=why))
                except Exception:  # hostile input: one odd archive must not end the report
                    sources.append(report.Source(str(path), error=unreadable))
                else:
                    note = damaged if listing.damaged or listing.warnings else ""
                    sources.append(report.Source(str(path), listing.entries, note))
            return render(title, report.tables(sources, choice, labels))

        def done(value: object) -> None:
            self._busy(False)
            if cancel.is_set():
                return
            if isinstance(value, str):
                then(title, value)
            else:
                self.status.setText(self.tr("The report could not be made."))

        self._busy(True)
        self.w.background.run(work, done)

    def _busy(self, busy: bool) -> None:
        self.status.setText(self.tr("Reading the archives…") if busy else "")
        self.save_button.setEnabled(not busy)
        self.show_button.setEnabled(not busy)

    def _save(self, path: Path, text: str) -> None:
        try:
            path.write_bytes(text.encode("utf-8"))
        except OSError as error:
            self.status.setText(
                self.tr("The report could not be saved: {error}").format(
                    error=escape_text(error.strerror or type(error).__name__)
                )
            )
            return
        self.status.setText(self.tr("Saved to {path}").format(path=escape_text(str(path))))

    def _show(self, title: str, text: str) -> None:
        data = text.encode("utf-8")
        if not self.as_html.isChecked():
            viewer = ViewerDialog(title, Content(data[:VIEW_LIMIT], len(data)), self)
            viewer.as_text.setChecked(True)  # whatever the viewer is set to start with
            self.viewer = viewer
            viewer.open()
            return
        try:
            path = self.w.temp.new_folder() / "report.html"
            path.write_bytes(data)
        except OSError:
            self.status.setText(self.tr("The report could not be made."))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.status.setText(self.tr("No program could show the report. Save it instead."))


def show_report(window: MainWindow) -> None:
    archives = [] if window.in_archive else window._archives()
    if not window.in_archive and not archives:
        window._tell(
            window.tr("Generate report"),
            window.tr("Open an archive, or select one or more archives first."),
        )
        return
    ReportDialog(window, archives).open()


def list_table(window: MainWindow) -> report.Table:
    """The file list as shown: its columns in their order, the selected rows or all."""
    model, view = window.model, window.view
    header = view.horizontalHeader()
    columns = sorted(
        (c for c in range(model.columnCount()) if not view.isColumnHidden(c)),
        key=header.visualIndex,
    )
    chosen = {id(node) for node in window._selected()}
    rows = range(model.offset, model.rowCount())
    if chosen:
        rows_shown = [r for r in rows if id(model.node(r)) in chosen]
    else:
        rows_shown = list(rows)
    return report.Table(
        [str(model.headerData(c, header.orientation())) for c in columns],
        [[str(model.index(r, c).data() or "") for c in columns] for r in rows_shown],
        frozenset(n for n, c in enumerate(columns) if c in (SIZE, PACKED)),
    )


def print_list(window: MainWindow) -> None:
    if window.in_archive:
        title = "/".join(part for part in (window.archive, window.folder.path) if part)
    else:
        title = window.cwd
    # Built first: the list may change while the print dialog is open.
    document = QTextDocument()
    document.setHtml(report.render_html(title, [list_table(window)]))
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dialog = QPrintDialog(printer, window)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        document.print_(printer)
