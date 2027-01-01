"""Tools → Benchmark: choose the threads, run the job, show and copy the figures."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from day41.core import benchmark
from day41.core.benchmark import Result
from day41.core.formats import ZIP
from day41.core.models import ArchiveError
from day41.core.operations import (
    ConflictCallback,
    JobControl,
    ProgressCallback,
    Report,
)
from day41.core.settings import SettingsStore
from day41.ui.dialogs import _plain
from day41.ui.jobs import Outcome, Task

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


class BenchmarkDialog(QDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Benchmark"))
        self.threads = QComboBox()
        for count in benchmark.thread_choices():
            self.threads.addItem(str(count), count)
        self.threads.setCurrentIndex(self.threads.count() - 1)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.run_button = QPushButton(self.tr("&Run"))
        self.copy_button = QPushButton(self.tr("&Copy"))
        self.copy_button.setEnabled(False)
        buttons.addButton(self.run_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        self.copy_button.clicked.connect(
            lambda _=False: QGuiApplication.clipboard().setText(self.text.toPlainText())
        )
        form = QFormLayout()
        note = self.tr("Day 41's measurement, not comparable with WinRAR's figures.")
        form.addRow(_plain(note))
        form.addRow(self.tr("Threads:"), self.threads)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.text)
        layout.addWidget(buttons)
        self.resize(480, 340)

    def show_result(self, result: Result) -> None:
        lines = [
            self.tr("Day 41's measurement, not comparable with WinRAR's figures."),
            "",
            self.tr("Engine: {name} {version}").format(name=result.engine, version=result.version),
            self.tr("Threads: {n}").format(n=result.threads),
            self.tr("Compression level: {n}").format(n=result.level),
            self.tr("Compression speed: {speed} MB/s").format(speed=f"{result.compress_speed:.1f}"),
            self.tr("Test speed: {speed} MB/s").format(speed=f"{result.test_speed:.1f}"),
            self.tr("Resulting ratio: {percent} %").format(percent=f"{result.ratio * 100:.1f}"),
            self.tr("Data size: {n} MiB").format(n=result.data_bytes // (1024 * 1024)),
            self.tr("Time: {seconds} s").format(seconds=f"{result.seconds:.2f}"),
        ]
        self.text.setPlainText("\n".join(lines))
        self.run_button.setText(self.tr("&Run again"))
        self.copy_button.setEnabled(True)


class Benchmarker:
    def __init__(self, window: MainWindow) -> None:
        self.w = window
        self.dialog: BenchmarkDialog | None = None

    def open(self) -> None:
        if self.dialog is None:
            self.dialog = BenchmarkDialog(self.w)
            self.dialog.run_button.clicked.connect(lambda _=False: self.start())
        try:
            single = benchmark.chosen_format(self.w._backend) is ZIP
        except ArchiveError:
            single = False
        # libarchive's deflate uses one thread: there is nothing to choose.
        self.dialog.threads.setEnabled(not single)
        # Not modal: the progress window must stay usable.
        self.dialog.show()
        self.dialog.raise_()

    def start(self) -> None:
        w, dialog = self.w, self.dialog
        if dialog is None:
            return
        threads: int = dialog.threads.currentData()
        level = int(str(SettingsStore().load()["level"]))
        found: list[Result] = []  # appended by the worker thread
        names = {
            benchmark.PREPARE: w.tr("Preparing the test data"),
            benchmark.COMPRESS: w.tr("Compressing"),
            benchmark.TEST: w.tr("Testing"),
        }

        def run(
            password: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            found.append(
                benchmark.measure(
                    w._backend,
                    w.temp.new_folder(),
                    threads,
                    level,
                    progress,
                    control,
                    names.__getitem__,
                )
            )
            return Report()

        def done(outcome: Outcome) -> None:
            if found:
                dialog.show_result(found[0])
            dialog.show()
            dialog.raise_()

        dialog.hide()  # the progress window takes its place
        w._start("benchmark", [Task(w.tr("Benchmark"), "benchmark", run)], done)
