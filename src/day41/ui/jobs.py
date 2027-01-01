"""Runs create, extract and test jobs in worker threads and shows their progress."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from day41.core import errorlog
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    Conflict,
    ConflictCallback,
    Decision,
    JobControl,
    Progress,
    ProgressCallback,
    Report,
)
from day41.core.settings import SettingsStore
from day41.ui.attention import Awake
from day41.ui.dialogs import OverwriteDialog
from day41.ui.entry_model import escape_text
from day41.ui.messages import PASSWORD_KINDS

UPDATE_MS = 50  # at most 20 progress updates a second

Run = Callable[[str | None, ProgressCallback, JobControl, ConflictCallback], Report]
# (archive name, was wrong, answer) -> the open dialog
AskPassword = Callable[[str, bool, Callable[[str | None], None]], QDialog]


class _Relay(QObject):
    call = Signal(object)


@cache
def _relay() -> _Relay:
    """Belongs to no window and is never deleted. A thread that emits a signal of an
    object that Qt is deleting crashes the application. First called in the UI thread."""
    relay = _Relay()
    relay.call.connect(lambda function: function(), Qt.ConnectionType.QueuedConnection)
    return relay


def _post(owner: QObject, function: Callable[[], object]) -> None:
    """From a worker: call ``function`` in the UI thread, unless ``owner`` is gone by then."""
    try:
        _relay().call.emit(lambda: function() if shiboken6.isValid(owner) else None)
    except RuntimeError:  # application is shutting down
        pass


class Background(QObject):
    """Run a blocking call in a thread and hand its outcome to the UI thread."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.threads: list[threading.Thread] = []
        _relay()

    def run(self, function: Callable[[], Any], then: Callable[[Any], None]) -> None:
        """``then`` gets the result, or the exception that was raised."""

        def work() -> None:
            try:
                value = function()
            except Exception as error:  # a worker must always answer
                value = error
            _post(self, lambda: then(value))

        thread = threading.Thread(target=work, daemon=True)
        self.threads = [t for t in self.threads if t.is_alive()]
        self.threads.append(thread)
        thread.start()

    def wait(self, timeout: float) -> None:
        for thread in self.threads:
            thread.join(timeout)


@dataclass
class Task:
    """One archive's share of a job."""

    title: str
    archive_name: str
    run: Run
    password: str | None = field(default=None, repr=False)
    target: Path | None = None  # the archive it works on
    typed: bool = False  # the password was asked for, for this task


@dataclass
class Outcome:
    # "create", "extract", "test", "scan", "repair", "reconstruct", "protect" or "convert"
    kind: str
    report: Report | None = None  # of the last task that finished
    files_done: int = 0
    files_skipped: int = 0
    problems: list[str] = field(default_factory=list)
    # (archive name, error) for jobs that did not finish
    errors: list[tuple[str, ArchiveError]] = field(default_factory=list)
    worst: ErrorKind | None = None
    cancelled: bool = False
    password: str | None = field(default=None, repr=False)  # the last one that worked
    target: Path | None = None  # where it worked
    typed: bool = False  # and whether it was asked for

    @property
    def ok(self) -> bool:
        return not (self.errors or self.worst or self.cancelled)


@dataclass
class _Question:
    conflict: Conflict
    control: JobControl
    answered: threading.Event = field(default_factory=threading.Event)
    decision: Decision | None = None


class ProgressWindow(QDialog):
    cancel_requested = Signal()
    background_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.action = self._label()
        self.current = self._label()
        self.file_bar = QProgressBar()
        self.elapsed = self._label()
        self.left_title = self._label(self.tr("Time left (estimate):"))
        self.left = self._label()
        self.total_bar = QProgressBar()
        self.background_button = QPushButton(self.tr("&Background"))
        self.pause_button = QPushButton(self.tr("&Pause"))
        self.cancel_button = QPushButton(self.tr("Cancel"))
        self.background_button.clicked.connect(self.background_requested)
        self.cancel_button.clicked.connect(self.cancel_requested)
        layout = QVBoxLayout(self)
        self.extra = QVBoxLayout()
        for widget in (self.action, self.current, self.file_bar):
            layout.addWidget(widget)
        for title, value in (
            (self._label(self.tr("Elapsed time:")), self.elapsed),
            (self.left_title, self.left),
        ):
            row = QHBoxLayout()
            row.addWidget(title)
            row.addStretch()
            row.addWidget(value)
            layout.addLayout(row)
        layout.addWidget(self.total_bar)
        layout.addLayout(self.extra)
        buttons = QHBoxLayout()
        buttons.addStretch()
        for button in (self.background_button, self.pause_button, self.cancel_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.setMinimumWidth(460)

    def _label(self, text: str = "") -> QLabel:
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setMinimumWidth(1)  # a long file name must not widen the window
        return label

    def reject(self) -> None:  # Esc and the close button
        self.cancel_requested.emit()

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.cancel_requested.emit()


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"


class JobController(QObject):
    """One job at a time: a queue of tasks, progress, conflicts and passwords."""

    finished = Signal(object)  # Outcome
    status_changed = Signal(str)  # text for the status bar while in the background

    def __init__(self, ask_password: AskPassword, parent: QWidget) -> None:
        super().__init__(parent)
        self._ask_password = ask_password
        self._widget = parent
        self.window: ProgressWindow | None = None
        self.overwrite_dialog: OverwriteDialog | None = None
        self._password_dialog: QDialog | None = None
        self.control = JobControl()
        self.updates = 0
        self.in_background = False
        self.window_opened: Callable[[ProgressWindow], None] = lambda _: None
        self._queue: list[Task] = []
        self._outcome: Outcome | None = None
        self._thread: threading.Thread | None = None
        self._latest: Progress | None = None
        self._lock = threading.Lock()
        self._sticky: Decision | None = None
        self._spent = 0.0
        self._copying = False
        self._phase_began = 0.0  # in time spent; what is left is counted from here
        self._since: float | None = None
        self.awake = Awake()
        self.watched = True  # a Day 41 window was active when the last job ended
        self._timer = QTimer(self)
        self._timer.setInterval(UPDATE_MS)
        self._timer.timeout.connect(self._refresh)
        _relay()

    @property
    def busy(self) -> bool:
        return self._outcome is not None

    def start(self, kind: str, tasks: list[Task]) -> bool:
        if self.busy or not tasks:
            return False
        self._outcome = Outcome(kind)
        self._log_errors = bool(SettingsStore().load()["error_log"])
        self._queue = list(tasks)
        self.control = JobControl()
        self._sticky = None
        self._spent, self._since = 0.0, time.monotonic()
        self.in_background = False
        self.window = ProgressWindow(self._widget)
        self.window.cancel_requested.connect(self.cancel)
        self.window.background_requested.connect(self.to_background)
        self.window.pause_button.clicked.connect(lambda _=False: self.toggle_pause())
        self.window_opened(self.window)
        self.window.show()
        self._timer.start()
        self._next()
        return True

    def _update_awake(self) -> None:
        """Only while work goes on: sleep does no harm to a job that waits for the user."""
        waits = self.overwrite_dialog is not None or self._password_dialog is not None
        if self.busy and not self.control.paused and not waits:
            self.awake.hold(self._widget.tr("A job is running"))
        else:
            self.awake.release()

    def wait(self, timeout: float = 10.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def stop_and_wait(self, timeout: float) -> None:
        """For quitting: cancel and give the engine a moment to end."""
        if self.busy:
            self.control.stop()
            self.wait(timeout)

    def _next(self) -> None:
        task = self._queue[0]
        window = self.window
        if window is None:
            return
        window.setWindowTitle(escape_text(task.title))
        window.action.setText(escape_text(task.title))
        window.current.clear()
        window.file_bar.setValue(0)
        window.total_bar.setRange(0, 100)
        window.total_bar.setValue(0)
        self._copying, self._phase_began = False, self._spent_now()
        window.left.clear()
        window.left.hide()
        window.left_title.hide()
        with self._lock:
            self._latest = None
        control = self.control

        def progress(value: Progress) -> None:
            with self._lock:
                self._latest = value

        def on_conflict(conflict: Conflict) -> Decision | None:
            if self._sticky is not None:
                return self._sticky
            question = _Question(conflict, control)
            _post(self, lambda: self._on_asked(question))
            while not question.answered.wait(0.05):
                if control.cancel.is_set():
                    return None
            if question.decision is not None and question.decision.apply_to_all:
                self._sticky = question.decision
            return question.decision

        password = task.password
        self._update_awake()

        def work() -> None:
            result: object
            try:
                result = task.run(password, progress, control, on_conflict)
            except ArchiveError as error:
                result = error
            except Exception as error:  # only the type: the text could quote arguments
                result = ArchiveError(ErrorKind.UNKNOWN, type(error).__name__)
            _post(self, lambda: self._on_task_done(result))

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def _spent_now(self) -> float:
        return self._spent + (time.monotonic() - self._since if self._since is not None else 0.0)

    def _refresh(self) -> None:
        window = self.window
        if window is None:
            return
        spent = self._spent_now()
        window.elapsed.setText(_clock(spent))
        with self._lock:
            value, self._latest = self._latest, None
        if value is None:
            return
        self.updates += 1
        text = window.tr("Copying the archive") if value.copying else escape_text(value.current)
        window.current.setText(text)
        window.current.setToolTip("")
        if value.file_percent is not None:
            window.file_bar.setValue(value.file_percent)
        window.file_bar.setVisible(value.file_percent is not None)
        total = value.total_percent
        if total is None:
            if value.unknown or self._copying:  # the copy is done: show that work goes on
                self._copying = False
                self._phase_began = spent
                window.total_bar.setRange(0, 0)
                if self.in_background:
                    self.status_changed.emit(window.windowTitle())
            return
        if self._copying and not value.copying:
            self._phase_began = spent
        self._copying = value.copying
        window.total_bar.setRange(0, 100)
        window.total_bar.setValue(total)
        spent -= self._phase_began
        # How long the engine needs after the copy is not known.
        if total > 0 and spent >= 1 and not value.copying:
            window.left.setText(_clock(spent * (100 - total) / total))
            window.left.show()
            window.left_title.show()
        if self.in_background:
            self.status_changed.emit(f"{window.windowTitle()}: {total} %")

    def toggle_pause(self) -> None:
        window = self.window
        if window is None:
            return
        if self.control.paused:
            self.control.resume()
            self._since = time.monotonic()
            window.pause_button.setText(window.tr("&Pause"))
        else:
            self.control.pause()
            if self._since is not None:
                self._spent += time.monotonic() - self._since
                self._since = None
            window.pause_button.setText(window.tr("&Continue"))
        self._update_awake()

    def to_background(self) -> None:
        if self.window is not None:
            self.in_background = True
            self.window.hide()
            self.status_changed.emit(self.window.windowTitle())

    def to_foreground(self) -> None:
        if self.window is not None:
            self.in_background = False
            self.status_changed.emit("")
            self.window.show()
            self.window.raise_()

    def cancel(self) -> None:
        if not self.busy:
            return
        self.control.stop()
        if self.overwrite_dialog is not None:
            self.overwrite_dialog.reject()
        if self._password_dialog is not None:
            self._password_dialog.reject()
        if self.window is not None:
            self.window.cancel_button.setEnabled(False)
            self.window.pause_button.setEnabled(False)

    def _on_asked(self, question: _Question) -> None:
        if question.control.cancel.is_set():
            return
        if self.in_background:
            self.to_foreground()
        dialog = OverwriteDialog(question.conflict, self.window)
        self.overwrite_dialog = dialog
        self._update_awake()

        def finished(_: int) -> None:
            self.overwrite_dialog = None
            question.decision = dialog.decision
            if dialog.decision is None:
                self.control.stop()
            question.answered.set()
            self._update_awake()
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()

    def _on_task_done(self, result: object) -> None:
        outcome = self._outcome
        if outcome is None:
            return
        task = self._queue[0]
        cancelled = self.control.cancel.is_set()
        if isinstance(result, ArchiveError):
            if result.kind in PASSWORD_KINDS and not cancelled:
                self._retry_with_password(task, result)
                return
            if result.kind is ErrorKind.CANCELLED:
                cancelled = True
            else:
                outcome.errors.append((task.archive_name, result))
        elif isinstance(result, Report):
            outcome.report = result
            outcome.files_done += result.files_done
            outcome.files_skipped += result.files_skipped
            prefix = f"{task.archive_name}: " if len(self._queue) > 1 else ""
            outcome.problems += [prefix + p for p in result.problems]
            outcome.worst = result.worst or outcome.worst
            if result.worst not in PASSWORD_KINDS:
                outcome.password = task.password
                outcome.target, outcome.typed = task.target, task.typed
        self._queue.pop(0)
        if cancelled:
            outcome.cancelled = True
            self._finish()
        elif self._queue:
            self._next()
        else:
            self._finish()

    def _retry_with_password(self, task: Task, error: ArchiveError) -> None:
        def answer(password: str | None) -> None:
            self._password_dialog = None
            if password is None or self.control.cancel.is_set():
                if self._outcome is not None:
                    self._outcome.cancelled = True
                    self._finish()
            else:
                task.password, task.typed = password, True
                self._next()

        wrong = error.kind is ErrorKind.WRONG_PASSWORD
        self._password_dialog = self._ask_password(task.archive_name, wrong, answer)
        self._update_awake()

    def _finish(self) -> None:
        outcome, self._outcome = self._outcome, None
        self._update_awake()  # before anyone can ask for sleep
        self.watched = QApplication.activeWindow() is not None  # before the window goes
        self._timer.stop()
        self._queue = []
        self.in_background = False
        self.status_changed.emit("")
        if self._log_errors and outcome is not None:
            # A task carries the archive's name, not its path.
            for name, error in outcome.errors:
                errorlog.record(error.kind.name, outcome.kind, name, error.detail)
        if self.window is not None:
            self.window.hide()
            self.window.deleteLater()
            self.window = None
        self.finished.emit(outcome)
