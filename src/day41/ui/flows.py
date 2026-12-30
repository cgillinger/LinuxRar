"""The Add and Extract flows: dialog, checks, then jobs."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QFileDialog

from day41.backends.base import Capability
from day41.core.disk import DiskEntry
from day41.core.operations import (
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    PathMode,
    ProgressCallback,
    Report,
)
from day41.ui.add_dialog import AddDialog
from day41.ui.dialogs import ExtractDialog, default_name
from day41.ui.editing import trash
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Task

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


def volume_set(archive: Path) -> list[Path]:
    """Blocking. All files of the set that ``archive`` belongs to, judged by name."""
    part = re.fullmatch(r"(.*)\.part\d+\.rar", archive.name, re.IGNORECASE)
    if part:
        pattern = re.escape(part[1]) + r"\.part\d+\.rar"
    elif archive.name.lower().endswith(".rar"):
        stem = re.escape(archive.name[:-4])
        pattern = stem + r"\.(rar|r\d\d)"
    else:
        return [archive]
    return sorted(p for p in archive.parent.iterdir() if re.fullmatch(pattern, p.name))


def clean(report: Report) -> bool:
    return report.ok and not report.problems


class Flows:
    def __init__(self, window: MainWindow) -> None:
        self.w = window

    # Add

    def add_files(self) -> None:
        w = self.w
        if w.add_dialog is not None:
            return
        w._with_license(self._add_allowed)

    def _add_allowed(self) -> None:
        w = self.w
        if w.license_state is not None and not w.license_state.may_write:
            w._offer_key()
        elif w.in_archive:
            dialog = QFileDialog(w, w.tr("Select files to add"), w.cwd)
            dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
            dialog.filesSelected.connect(lambda names: self.add_to_open_archive(names))
            w.file_dialog = dialog
            dialog.open()
        else:
            entries = [n for n in w._selected() if isinstance(n, DiskEntry)]
            if not entries:
                return
            if len(entries) == 1:
                only = entries[0]
                stem = only.name if only.is_dir else Path(only.name).stem
            else:
                stem = os.path.basename(w.cwd) or "archive"
            sources = [Path(e.path) for e in entries]
            self._show_add(Path(w.cwd, f"{stem}.rar"), sources, existing=False)

    def paste_into_archive(self, sources: list[Path], folder: str) -> None:
        """Into the folder of the open archive that the list shows."""
        w = self.w

        def show() -> None:
            if w.license_state is not None and not w.license_state.may_write:
                w._offer_key()
            elif w.in_archive and w.add_dialog is None:
                self._show_add(Path(w.archive), sources, existing=True, into=folder)

        if w.add_dialog is None:
            w._with_license(show)

    def add_to_open_archive(self, names: list[str]) -> None:
        w = self.w
        if names and w.in_archive:
            self._show_add(Path(w.archive), [Path(n) for n in names], existing=True)

    def _show_add(self, archive: Path, sources: list[Path], existing: bool, into: str = "") -> None:
        w = self.w
        can = w._backend.capabilities
        dialog = AddDialog(
            archive,
            sources,
            w.cwd,
            bool(can & Capability.RECOVERY_RECORD),
            existing,
            w,
            bool(can & Capability.RECOVERY_VOLUMES),
            bool(can & Capability.EDIT),
        )
        w.add_dialog = dialog
        hidden = existing and w.listing is not None and w.listing.headers_encrypted
        secret = w._password if hidden else None

        def finished(result: int) -> None:
            w.add_dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                return
            lock, to_trash = dialog.lock.isChecked(), dialog.trash_sources

            def prepare() -> tuple[list[CreateOptions], str]:
                jobs = dialog_jobs
                taken = [o.archive.name for o in jobs if not existing and o.archive.exists()]
                return jobs, taken[0] if taken else ""

            # Looking at the sources may hang on a slow mount, so not here.
            dialog_jobs = dialog.all_options()
            for job in dialog_jobs:
                job.into = into
            dialog.password.clear()
            dialog.repeat.clear()
            if existing and secret is not None and dialog_jobs[0].password is None:
                dialog_jobs[0].password, dialog_jobs[0].encrypt_names = secret, True

            def ready(value: object) -> None:
                if not isinstance(value, tuple):
                    return
                jobs, taken = value

                def go() -> None:
                    self._create(jobs, lock, to_trash)

                if not taken:
                    go()
                    return
                text = w.tr(
                    "{name} already exists. Your files will be added to it, and stored files "
                    "may be replaced. Continue?"
                ).format(name=escape_text(taken))
                w._ask(w.tr("Archive exists"), text, go)

            w.background.run(prepare, ready)

        dialog.finished.connect(finished)
        dialog.open()

    def _create(self, jobs: list[CreateOptions], lock: bool, to_trash: bool) -> None:
        w = self.w

        def task(options: CreateOptions) -> Task:
            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                options.password = password
                report = w._backend.create(options, progress, control)
                if not clean(report) or control.cancel.is_set():
                    return report
                if lock:
                    w._backend.lock(options.archive, password, progress, control)
                if to_trash:
                    archive = options.archive.resolve()
                    if any(archive.is_relative_to(s.resolve()) for s in options.sources):
                        report.problems.append(
                            "nothing was moved to the trash: the archive is among the files"
                        )
                    else:
                        report.problems += trash(options.sources)
                    if report.problems:
                        report.worst = report.worst or w._warning_kind
                return report

            name = options.archive.name
            title = w.tr("Creating archive {name}").format(name=name)
            return Task(title, name, run, options.password)

        w._start("create", [task(o) for o in jobs])

    # Extract

    def _base(self) -> str:
        w = self.w
        return w.folder.path if w.in_archive else ""

    def extract_to(self) -> None:
        w = self.w
        archives = w._archives()
        if not archives or w.extract_dialog is not None:
            return
        entries, base = w._entries(), self._base()
        several = len(archives) > 1
        destination = archives[0].parent
        if not several:
            destination /= default_name(archives[0])
        dialog = ExtractDialog(str(destination), w, several, entries is not None)
        w.extract_dialog = dialog

        def finished(result: int) -> None:
            w.extract_dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                return
            jobs = [dialog.options(a, entries, base) for a in archives]
            self._extract(jobs, dialog.show_folder.isChecked(), dialog.trash_archive)

        dialog.finished.connect(finished)
        dialog.open()

    def extract_now(self) -> None:
        w = self.w
        entries, base = w._entries(), self._base()
        jobs = [
            ExtractOptions(
                a,
                a.parent / default_name(a),
                entries,
                path_mode=PathMode.RELATIVE,
                base=base,
            )
            for a in w._archives()
        ]
        self._extract(jobs, show_folder=False, to_trash=False)

    def _extract(self, jobs: list[ExtractOptions], show_folder: bool, to_trash: bool) -> None:
        w = self.w

        def task(options: ExtractOptions) -> Task:
            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                w._require_archive(options.archive)
                options.password = password
                report = w._backend.extract(options, progress, control, on_conflict)
                if (
                    to_trash
                    and clean(report)
                    and not report.files_skipped
                    and options.entries is None
                    and not control.cancel.is_set()
                ):
                    report.problems += trash(volume_set(options.archive))
                    if report.problems:
                        report.worst = w._warning_kind
                return report

            name = options.archive.name
            title = w.tr("Extracting from {name}").format(name=name)
            return Task(title, name, run)

        if not jobs:
            return
        show = jobs[0].destination if show_folder else None
        w._start_reading("extract", [task(o) for o in jobs], jobs[0].entries, show=show)
