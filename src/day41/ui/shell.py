"""The command line, and the jobs a file manager starts from its context menu.

A job runs in the ordinary window with the ordinary dialogs. The window closes when
the job is done or given up, and stays open when there is something to read.
"""

from __future__ import annotations

import argparse
import os
import re
from collections.abc import Sequence
from enum import Enum
from pathlib import Path

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox

from day41.backends.base import Capability
from day41.core.models import ErrorKind
from day41.core.operations import CreateOptions
from day41.ui.entry_model import escape_text
from day41.ui.flows import suggested_archive
from day41.ui.jobs import Outcome
from day41.ui.main_window import MainWindow
from day41.ui.messages import error_text


class Action(Enum):
    """The value is the command line option."""

    EXTRACT = "extract"  # "Extract files…"
    EXTRACT_HERE = "extract-here"
    EXTRACT_TO_FOLDER = "extract-to-folder"
    ADD = "add"  # "Add to archive…"
    ADD_TO_NAME = "add-to-name"  # 'Add to "name.rar"'
    TEST = "test"


_HELP = {
    Action.EXTRACT: "ask where and how to extract the archives",
    Action.EXTRACT_HERE: "extract the archives into the folder they are in",
    Action.EXTRACT_TO_FOLDER: "extract each archive into a folder named after it",
    Action.ADD: "ask how to add the files to an archive",
    Action.ADD_TO_NAME: "add the files to an archive named after them",
    Action.TEST: "test the archives",
}


def parse_arguments(arguments: Sequence[str]) -> tuple[Action | None, list[Path]]:
    """File names after "--" are never taken for options."""
    parser = argparse.ArgumentParser(prog="day41", allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    for action in Action:
        group.add_argument(
            f"--{action.value}",
            dest="action",
            action="store_const",
            const=action,
            help=_HELP[action],
        )
    parser.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help="archive or folder to open, or the files to work on",
    )
    args = parser.parse_args(list(arguments))
    # An empty argument is what a launcher passes for "no file".
    files = [Path(os.path.abspath(f)) for f in args.files if f]
    if args.action is not None and not files:
        parser.error(f"--{args.action.value} needs at least one file")
    return args.action, files


def one_per_set(archives: list[Path]) -> list[Path]:
    """Selecting every volume of a set must not extract the set once per volume."""
    first: dict[object, tuple[int, Path]] = {}
    for path in dict.fromkeys(archives):
        part = re.fullmatch(r"(.*)\.part(\d+)\.rar", path.name, re.IGNORECASE)
        key, number = ((path.parent, part[1]), int(part[2])) if part else (path, 0)
        if key not in first or number < first[key][0]:
            first[key] = number, path
    return [path for _, path in first.values()]


class ShellJob(QObject):
    """One command line: open a path, or do one job on some files and close."""

    def __init__(self, window: MainWindow, action: Action | None, files: list[Path]) -> None:
        super().__init__(window)
        self.w = window
        self.action = action
        self.files = files
        self._started = False
        self._over = False

    def start(self) -> None:
        self.w.listing_finished.connect(self._listed)
        if self.action is None:
            self.w.open_path(self.files[0] if self.files else Path.home())
        else:
            # The job works on the files; show the folder they are in.
            self.w.open_path(self.files[0].parent, select=self.files[0].name)

    def _listed(self) -> None:
        if self._started:
            return
        self._started = True
        if self.action is None:
            # Without rar most buttons are grey; say why.
            if self.w.notice.isHidden() and not self._can_create():
                self.w._set_notice(error_text(ErrorKind.ENGINE_MISSING))
            return
        files, action = self.files, self.action

        def look() -> list[tuple[Path, bool]]:
            for path in files:
                path.stat()  # raises for a missing file
            return [(path, path.is_dir()) for path in files]

        def looked(found: object) -> None:
            if isinstance(found, OSError):
                name = escape_text(str(found.filename or ""))
                self.w._tell(self.w.tr("Problems"), f"{name}: {found.strerror}")
            elif isinstance(found, list):
                self._run(action, found)

        self.w.background.run(look, looked)

    def _can_create(self) -> bool:
        return bool(self.w._backend.capabilities & Capability.CREATE)

    def _run(self, action: Action, found: list[tuple[Path, bool]]) -> None:
        w = self.w
        w.jobs.finished.connect(self._finished)
        if action in (Action.ADD, Action.ADD_TO_NAME):
            w._with_license(lambda: self._add(action, found))
            return
        archives = one_per_set([path for path, _ in found])
        if action is Action.EXTRACT:
            w.flows.extract_to(archives, abandoned=self._close)
        elif action is Action.EXTRACT_HERE:
            w.flows.extract_now(archives, here=True)
        elif action is Action.EXTRACT_TO_FOLDER:
            w.flows.extract_now(archives)
        else:
            w.test_files(archives)

    def _add(self, action: Action, found: list[tuple[Path, bool]]) -> None:
        w = self.w
        if not self._can_create():
            w._tell(w.tr("Problems"), error_text(ErrorKind.ENGINE_MISSING))
            return
        if w.license_state is not None and not w.license_state.may_write:
            w._offer_key()
            self._close_if_declined(w.message)
            return
        sources = [path for path, _ in found]
        folder = sources[0].parent
        target = suggested_archive(found, str(folder))
        while target in sources:  # never add an archive to itself
            target = target.with_name(f"{target.stem}_new.rar")
        if action is Action.ADD:
            w.flows._show_add(target, sources, existing=False, abandoned=self._close)
            return

        def create() -> None:
            w.flows._create([CreateOptions(target, sources)], lock=False, to_trash=False)

        def looked(exists: object) -> None:
            if exists is True:
                w.flows.confirm_existing(target.name, create, self._close)
            elif exists is False:
                create()

        w.background.run(target.exists, looked)

    def _close_if_declined(self, box: QMessageBox | None) -> None:
        if box is None:
            return

        def finished(_: int) -> None:
            clicked = box.clickedButton()
            if clicked is None or box.buttonRole(clicked) != QMessageBox.ButtonRole.YesRole:
                self._close()

        box.finished.connect(finished)

    def _finished(self, outcome: Outcome) -> None:
        """Connected after the window's own handler, so the report is already up."""
        self.w.jobs.finished.disconnect(self._finished)
        # The user has queued more, or asked for sleep or shut down when done.
        if self.w.jobs.busy or self.w.queue.pending or self.w.countdown is not None:
            return
        if outcome.errors or outcome.worst is not None or (outcome.problems and not outcome.ok):
            return
        if outcome.ok and outcome.kind == "test" and self.w.message is not None:
            self.w.message.finished.connect(lambda _: self._close())
        else:
            self._close()

    def _close(self) -> None:
        if not self._over:
            self._over = True
            QTimer.singleShot(0, self.w.close)
