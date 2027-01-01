"""Tools → Convert archives: the dialog, one job per archive, and what came of it."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from day41.backends.shared.convert import convert
from day41.core import errorlog
from day41.core.convert import Converted, ConvertOptions
from day41.core.formats import RAR, Choice, Format
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    JobControl,
    ProgressCallback,
    Report,
)
from day41.core.settings import SettingsStore
from day41.ui.dialogs import _ok_cancel, _PathEdit, _plain
from day41.ui.editing import trash
from day41.ui.entry_model import escape_text, format_size
from day41.ui.flows import volume_set
from day41.ui.jobs import Outcome, Task
from day41.ui.messages import PASSWORD_KINDS, error_text

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


class ConvertDialog(QDialog):
    def __init__(self, count: int, formats: tuple[Format, ...], parent: QWidget) -> None:
        super().__init__(parent)
        self.formats = formats
        self.setWindowTitle(self.tr("Convert archives"))
        self.format = QComboBox()
        for found in formats:
            self.format.addItem(found.name)
        self.level = QComboBox()
        for level, text in enumerate(
            (
                self.tr("Store"),
                self.tr("Fastest"),
                self.tr("Fast"),
                self.tr("Normal"),
                self.tr("Good"),
                self.tr("Best"),
            )
        ):
            self.level.addItem(text, level)
        self.level.setCurrentIndex(3)
        self.solid = QCheckBox(self.tr("Create &solid archive"))
        self.recovery = QCheckBox(self.tr("Add &recovery record"))
        self.folder = _PathEdit()
        self.folder.set_path("")
        self.folder.setPlaceholderText(self.tr("Beside each source archive"))
        browse = QPushButton(self.tr("&Browse…"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        self.delete = QCheckBox(self.tr("Move original archives to the trash after conversion"))
        form = QFormLayout()
        form.addRow(_plain(self.tr("Archives to convert: {n}").format(n=count)))
        form.addRow(self.tr("Archive format:"), self.format)
        form.addRow(self.tr("Compression method:"), self.level)
        form.addRow(self.solid)
        form.addRow(self.recovery)
        form.addRow(self.tr("Destination folder:"), row)
        form.addRow(self.delete)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(520)
        self.format.currentIndexChanged.connect(lambda _: self._update())
        self._update()

    def _update(self) -> None:
        kind = self.formats[self.format.currentIndex()]
        self.level.setEnabled(bool(kind.choices & Choice.LEVEL))
        self.solid.setEnabled(bool(kind.choices & Choice.SOLID))
        self.recovery.setEnabled(kind == RAR)

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.tr("Destination folder"))
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.fileSelected.connect(self.folder.set_path)
        dialog.open()

    def options(self) -> ConvertOptions:
        typed = self.folder.path()
        return ConvertOptions(
            self.formats[self.format.currentIndex()],
            level=self.level.currentData(),
            solid=self.solid.isEnabled() and self.solid.isChecked(),
            recovery=self.recovery.isEnabled() and self.recovery.isChecked(),
            folder=Path(os.path.abspath(os.path.expanduser(typed))) if typed else None,
            trash_original=self.delete.isChecked(),
        )


class SummaryDialog(QDialog):
    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Convert archives"))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)
        self.resize(560, 320)


Result = Converted | tuple[Path, ArchiveError]


class Converter:
    def __init__(self, window: MainWindow) -> None:
        self.w = window
        self.dialog: ConvertDialog | None = None
        self.summary: SummaryDialog | None = None

    def ask(self) -> None:
        w = self.w
        archives = w._archives()
        formats = w._backend.creatable
        if not archives or not formats or self.dialog is not None:
            return
        dialog = ConvertDialog(len(archives), formats, w)
        self.dialog = dialog

        def finished(result: int) -> None:
            self.dialog = None
            dialog.deleteLater()
            if result == QDialog.DialogCode.Accepted:
                self.start(archives, dialog.options())

        dialog.finished.connect(finished)
        dialog.open()

    def start(self, archives: list[Path], options: ConvertOptions) -> None:
        w = self.w
        results: list[Result] = []  # appended by the worker thread

        def task(archive: Path) -> Task:
            encoding = w.encoding_of(archive)

            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                found: list[Converted] = []

                def call(start: Path) -> Report:
                    found.append(
                        convert(
                            w._backend,
                            start,
                            volume_set(start),
                            options,
                            password,
                            progress,
                            control,
                            on_conflict,
                            encoding,
                            trash=trash,
                        )
                    )
                    return Report(files_done=1)

                # A failure is reported in the summary, so that one dialog tells all.
                try:
                    w._require_archive(archive)
                    report = w.flows.on_set(archive, call)
                except ArchiveError as error:
                    if error.kind in (*PASSWORD_KINDS, ErrorKind.CANCELLED):
                        raise
                    results.append((archive, error))
                    return Report()
                except OSError as error:
                    results.append((archive, ArchiveError(ErrorKind.READ, str(error.strerror))))
                    return Report()
                results.extend(found)
                return report

            title = w.tr("Converting {name}").format(name=archive.name)
            return Task(title, archive.name, run, target=archive)

        def done(outcome: Outcome) -> None:
            self._done(results)

        tasks = [task(a) for a in archives]
        w._start_reading("convert", tasks, None, done)

    def _done(self, results: list[Result]) -> None:
        w = self.w
        failed = [r for r in results if not isinstance(r, Converted)]
        # The job itself ended well: tell the queue that not everything did.
        if failed or any(isinstance(r, Converted) and r.problems for r in results):
            w._all_ok = False
        if failed and SettingsStore().load()["error_log"]:
            for source, error in failed:
                errorlog.record(error.kind.name, "convert", source.name, error.detail)
        if w.in_archive and not Path(w.archive).exists():
            w.open_path(Path(w.archive).parent)  # it is gone from under the window
        elif not w.in_archive:
            w._relist()
        if not results:
            return
        self.summary = SummaryDialog("\n\n".join(self._describe(r) for r in results), w)
        self.summary.open()

    def _describe(self, result: Result) -> str:
        w = self.w
        if not isinstance(result, Converted):
            source, error = result
            lines = [f"{escape_text(source.name)}: {error_text(error.kind)}"]
            if error.detail:
                lines.append(escape_text(error.detail[:2000]))
            return "\n".join(lines)
        text = w.tr("{name}: converted to {target} ({before} → {after})")
        lines = [
            text.format(
                name=escape_text(result.source.name),
                target=escape_text(str(result.target)),
                before=format_size(result.size_before),
                after=format_size(result.size_after),
            )
        ]
        if result.trashed:
            lines.append(w.tr("The original was moved to the trash."))
        if result.comment_dropped:
            lines.append(w.tr("The comment was dropped: the new format cannot hold one."))
        if result.metadata_dropped:
            lines.append(w.tr("Linux tags and permission lists were dropped."))
        if result.unencrypted:
            lines.append(w.tr("The new archive is not encrypted."))
        if result.kept and result.lossy:
            lines.append(w.tr("The original was kept, because not everything was carried over."))
        elif result.kept:
            lines.append(w.tr("The original was kept."))
        lines += [escape_text(p) for p in result.problems[:20]]
        return "\n".join(lines)
