"""Tools: convert an archive to a self-extractor, or remove the module (Alt+X).

One action for both: what it says follows from the open or selected archive, which is
read in a worker thread and never run.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QVBoxLayout, QWidget

from day41.backends.base import Capability
from day41.backends.rar.sfx import SfxReport
from day41.core.disk import DiskEntry
from day41.core.operations import (
    ConflictCallback,
    JobControl,
    ProgressCallback,
    Report,
)
from day41.ui.dialogs import _ok_cancel, _plain
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Outcome, Task

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


def action(window: MainWindow) -> QAction:
    return SfxCommand(window).action


def _wrapped(text: str) -> QLabel:
    label = _plain(text)
    label.setWordWrap(True)
    return label


class ConvertDialog(QDialog):
    def __init__(self, archive: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Convert {name} to SFX").format(name=escape_text(archive.name)))
        layout = QVBoxLayout(self)
        for text in (
            self.tr("Linux x86-64 console self-extractor (RARLAB's module)"),
            self.tr(
                "A new file named {name} is written beside the archive. An existing file is "
                "never replaced, and the archive is kept."
            ).format(name=escape_text(f"{archive.stem}.sfx")),
            self.tr("The recovery record and the lock of an archive are not carried over."),
        ):
            layout.addWidget(_wrapped(text))
        self.executable = QCheckBox(self.tr("&Make it executable"))
        layout.addWidget(self.executable)
        layout.addWidget(
            _wrapped(
                self.tr(
                    "The result is a program: RARLAB's module followed by the archive's data. "
                    "Tick this only if you mean to run it."
                )
            )
        )
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(480)


class SfxCommand(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.w = window
        self.dialog: ConvertDialog | None = None
        self._found: tuple[Path, bool] | None = None  # the archive, and has it a module
        self._asked = 0  # answers to older questions are dropped
        self.action = QAction(self._text(False), window)
        self.action.setShortcut(QKeySequence("Alt+X"))
        self.action.setEnabled(False)
        self.action.triggered.connect(lambda _=False: self.start())
        window.view.selectionModel().selectionChanged.connect(lambda *_: self.update())
        window.listing_finished.connect(self.update)
        window.jobs.finished.connect(lambda _: self.update())
        QTimer.singleShot(0, self, self.update)  # the window is not complete yet

    def _text(self, has_module: bool) -> str:
        if has_module:
            return self.tr("Remove S&FX module…")
        return self.tr("Convert archive to S&FX…")

    def _candidate(self) -> Path | None:
        """The one file the command could work on."""
        w = self.w
        if w.in_archive:
            listing = w.listing
            if listing is None or listing.format_name != "RAR" or listing.volume:
                return None
            return Path(w.archive)
        nodes = w._selected()
        if len(nodes) != 1 or not isinstance(nodes[0], DiskEntry) or nodes[0].is_dir:
            return None
        return Path(nodes[0].path)

    def update(self) -> None:
        self._asked += 1
        asked, path = self._asked, self._candidate()
        self.action.setVisible(bool(self.w.can() & Capability.SFX))
        self.action.setEnabled(False)
        self._found = None
        self.action.setText(self._text(False))
        if path is None or not self.action.isVisible():
            return

        def looked(state: object) -> None:
            if asked != self._asked or not isinstance(state, bool):
                return
            self._found = (path, state)
            self.action.setText(self._text(state))
            self.action.setEnabled(True)

        self.w.background.run(lambda: self.w._backend.sfx_state(path), looked)

    def start(self) -> None:
        if self._found is None or self.dialog is not None:
            return
        path, has_module = self._found
        if has_module:
            self._confirm_removal(path)
        elif self.w._backend.sfx_module() is None:
            self._tell_missing()
        else:
            self._ask_convert(path)

    def _tell_missing(self) -> None:
        w = self.w
        title = self.tr("Convert to SFX")
        text = self.tr(
            "The Linux SFX module default.sfx was not found. It comes with RARLAB's package "
            "“RAR for Linux”."
        )
        if w._can_get_engine():
            get = self.tr("&Get RAR…")
            w._ask(title, text, w.offer_engine, get)
        else:
            w._tell(title, text)

    def _ask_convert(self, path: Path) -> None:
        dialog = ConvertDialog(path, self.w)
        self.dialog = dialog

        def finished(result: int) -> None:
            self.dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                return
            executable = dialog.executable.isChecked()

            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                return self.w._backend.convert_sfx(path, executable, password, progress, control)

            title = self.tr("Converting {name} to SFX").format(name=path.name)
            self._submit(path, Task(title, path.name, run, target=path))

        dialog.finished.connect(finished)
        dialog.open()

    def _confirm_removal(self, path: Path) -> None:
        def yes() -> None:
            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                return self.w._backend.remove_sfx(path, password, progress, control)

            title = self.tr("Removing the SFX module from {name}").format(name=path.name)
            self._submit(path, Task(title, path.name, run, target=path))

        text = self.tr(
            "A copy of {name} without the SFX module is written beside it. The original is kept, "
            "and an existing file is never replaced. A recovery record and a lock are not "
            "carried over."
        ).format(name=escape_text(path.name))
        self.w._ask(self.tr("Remove SFX module"), text, yes, self.tr("&Remove"))

    def _submit(self, path: Path, task: Task) -> None:
        """Queued like creating, and the list is read again afterwards."""
        w = self.w

        def then(outcome: Outcome) -> None:
            report = outcome.report
            if outcome.ok and isinstance(report, SfxReport) and report.output is not None:
                name = escape_text(report.output.name)
                w._tell(self.tr("SFX"), self.tr("{name} was created.").format(name=name))

        if w.session.is_open(path):
            w._start_reading("create", [task], None, then)
        else:
            w._start("create", [task], then)
