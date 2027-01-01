"""Jobs that wait for the running one, and what to do when all are done."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from day41.ui.dialogs import _plain
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Outcome, Task

# "Wait if other jobs are active"
QUEUEABLE = (
    "create",
    "extract",
    "test",
    "scan",
    "convert",
    "benchmark",
)
COUNTDOWN = 30


@dataclass
class Pending:
    kind: str
    tasks: list[Task]
    then: Callable[[Outcome], None] | None
    archive: str  # the archive that was open when the job was asked for
    show: Path | None  # folder to show afterwards


def when_done_box(value: str, changed: Callable[[str], None]) -> QWidget:
    """The choice in the progress window."""
    box = QWidget()
    combo = QComboBox()
    for text, action in (
        (box.tr("Nothing"), ""),
        (box.tr("Play a sound"), "sound"),
        (box.tr("Show a notification"), "notify"),
        (box.tr("Sleep"), "sleep"),
        (box.tr("Shut down"), "shutdown"),
    ):
        combo.addItem(text, action)
    combo.setCurrentIndex(max(combo.findData(value), 0))
    combo.currentIndexChanged.connect(lambda _: changed(combo.currentData()))
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(_plain(box.tr("When done:")))
    row.addWidget(combo, 1)
    box.combo = combo  # type: ignore[attr-defined]
    return box


class CountdownDialog(QDialog):
    """Accepted when the time is up. Cancel, Esc and closing all stop it."""

    def __init__(self, action: str, parent: QWidget, seconds: int = COUNTDOWN) -> None:
        super().__init__(parent)
        self.action = action
        self.left = seconds
        self.setWindowTitle(self.tr("When done"))
        self.text = _plain("")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)
        self.setMinimumWidth(380)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.finished.connect(lambda _: self.timer.stop())
        self._show()
        self.timer.start()

    def _show(self) -> None:
        text = (
            self.tr("The computer goes to sleep in {n} seconds.")
            if self.action == "sleep"
            else self.tr("The computer shuts down in {n} seconds.")
        )
        self.text.setText(text.format(n=self.left))

    def tick(self) -> None:
        self.left -= 1
        if self.left <= 0:
            self.accept()
        else:
            self._show()


class QueuePanel(QGroupBox):
    """The waiting jobs, shown only while there are some."""

    def __init__(self) -> None:
        super().__init__()
        self.setTitle(self.tr("Waiting jobs (they start when the running one is done)"))
        self.pending: list[Pending] = []
        self.list = QListWidget()
        self.list.setMaximumHeight(90)
        self.remove_button = QPushButton(self.tr("Cancel waiting job"))
        self.remove_button.clicked.connect(lambda _=False: self.remove(self.list.currentRow()))
        row = QHBoxLayout(self)
        row.addWidget(self.list, 1)
        row.addWidget(self.remove_button, 0, Qt.AlignmentFlag.AlignTop)
        self.hide()

    def _fill(self) -> None:
        self.list.clear()
        self.list.addItems([escape_text(p.tasks[0].title) for p in self.pending])
        self.list.setCurrentRow(0)
        self.setVisible(bool(self.pending))

    def add(self, job: Pending) -> None:
        self.pending.append(job)
        self._fill()

    def remove(self, row: int) -> None:
        if 0 <= row < len(self.pending):
            del self.pending[row]
            self._fill()

    def take(self) -> Pending | None:
        if not self.pending:
            return None
        job = self.pending.pop(0)
        self._fill()
        return job

    def clear(self) -> None:
        self.pending = []
        self._fill()
