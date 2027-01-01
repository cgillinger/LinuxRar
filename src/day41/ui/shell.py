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

from day41.backends.base import Capability
from day41.core.formats import RAR, stem
from day41.core.operations import CreateOptions
from day41.ui.entry_model import escape_text
from day41.ui.flows import one_per_set, suggested_archive, takes_files
from day41.ui.jobs import Outcome
from day41.ui.main_window import MainWindow

_RAR_NAME = re.compile(r"\.(rar|r\d\d|rev|cbr|exe)$", re.IGNORECASE)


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
        installer = self.w.installer
        if (
            installer is not None
            and installer.supported()
            and installer.missing()
            and self._concerns_rar()
        ):
            self.w.offer_engine(self._go)
        else:
            self._go(False)

    def _go(self, installed: bool) -> None:
        """With whatever engine there is now."""
        if self.action is None:
            self.w.refresh_license(self.w.remind)
            self.w.background.run(self.w._backend.outdated_engine, self._warn_outdated)
            if installed and self.files:  # opening it failed without the engine
                self.w.open_path(self.files[0])
            # Without rar most buttons are grey; say why.
            elif (
                not any(f.name == RAR.name for f in self.w._backend.creatable)
                and self._concerns_rar()
                and (self.w.notice.isHidden() or not self._any_engine())
            ):
                self.w.tell_engine_missing()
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

    def _warn_outdated(self, version: object) -> None:
        # A notice already shown is about what the user just did; it stays.
        if not isinstance(version, tuple) or not self.w.notice.isHidden():
            return
        major, minor = version
        self.w._set_notice(
            self.w.tr(
                "rar {version} is installed. Version 7.30 or later fixes a security problem "
                "where files could be written outside the destination folder; please update RAR."
            ).format(version=f"{major}.{minor:02}")
        )

    def _concerns_rar(self) -> bool:
        """Whether to bring up the rar engine: not for work on other formats only."""
        # RAR is what gets created, and a plain start or a folder is about no format.
        if self.action in (Action.ADD, Action.ADD_TO_NAME):
            return True
        if self.action is None and (not self.files or str(self.files[0]) == self.w.cwd):
            return True
        return any(_RAR_NAME.search(path.name) for path in self.files)

    def _any_engine(self) -> bool:
        return self.w.installer is None or not self.w.installer.missing()

    def _can_create(self) -> bool:
        return bool(self.w._backend.capabilities & Capability.CREATE)

    def _run(self, action: Action, found: list[tuple[Path, bool]]) -> None:
        w = self.w
        w.jobs.finished.connect(self._finished)
        if action in (Action.ADD, Action.ADD_TO_NAME):
            self._add(action, found)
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
            w._tell(w.tr("Problems"), w.engine_missing_text())
            return
        sources = [path for path, _ in found]
        folder = sources[0].parent
        if action is Action.ADD:
            w.flows.add_new(found, str(folder), self._close, beside_sources=True)
            return
        # The menu entry promised this name, so no setting changes it.
        creatable = w._backend.creatable
        target = suggested_archive(found, str(folder), creatable)
        while target in sources:  # never add an archive to itself
            bare = stem(target.name)
            target = target.with_name(f"{bare}_new{target.name[len(bare) :]}")

        def create() -> None:
            w.flows._create([CreateOptions(target, sources)], lock=False, to_trash=False)

        def looked(exists: object) -> None:
            if exists is True and takes_files(target.name):
                w.flows.confirm_existing(target.name, create, self._close)
            elif exists is True:
                w.flows.refuse_existing(target.name, self._close)
            elif exists is False:
                create()

        w.background.run(target.exists, looked)

    def _finished(self, outcome: Outcome) -> None:
        """Connected after the window's own handler, so the report is already up."""
        self.w.jobs.finished.disconnect(self._finished)
        # The user has queued more, or asked for sleep or shut down when done.
        if self.w.jobs.busy or self.w.queue.pending or self.w.countdown is not None:
            return
        if outcome.errors or outcome.worst is not None or (outcome.problems and not outcome.ok):
            return
        if self.w.flows.after_deciding(self._close):
            return
        message = self.w.message  # a result, or what the Security settings left out
        if (
            outcome.ok
            and message is not None
            and (outcome.kind == "test" or (outcome.kind == "extract" and message.isVisible()))
        ):
            message.finished.connect(lambda _: self._close())
        else:
            self._close()

    def _close(self) -> None:
        if not self._over:
            self._over = True
            QTimer.singleShot(0, self.w.close)
