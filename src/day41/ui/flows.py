"""The Add and Extract flows: dialog, checks, then jobs."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Sequence
from dataclasses import replace
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
)

from day41.backends.base import Capability
from day41.backends.shared.sources import find_sources, stored_as
from day41.core import split, volumes
from day41.core.disk import DiskEntry
from day41.core.formats import RAR, Choice, Format, by_name, stem
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    PathMode,
    ProgressCallback,
    Report,
    UpdateMode,
)
from day41.core.profiles import ProfileStore
from day41.core.settings import SettingsStore
from day41.ui.add_dialog import AddDialog
from day41.ui.dialogs import ExtractDialog, default_name
from day41.ui.editing import trash
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Outcome, Task
from day41.ui.messages import error_text

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow


# How long a fixed folder on a mount that does not answer may hold a dialog back.
FOLDER_WAIT_MS = 1500
_NAMED = 10


def volume_set(archive: Path) -> list[Path]:
    """Blocking. All files of the set that ``archive`` belongs to, judged by name."""
    return split.whole_set(archive) if split.is_split(archive) else volumes.members(archive)


def one_per_set(archives: list[Path]) -> list[Path]:
    """Selecting every volume of a set must not extract the set once per volume.
    By name only: this runs in the window's thread."""
    first: dict[object, tuple[int, Path]] = {}
    split_zips = {(p.parent, e[0]) for p in archives if (e := split.earlier(p.name))}
    for path in dict.fromkeys(archives):
        volume = volumes.parse(path.name)
        numbered = split.numbered(path.name)
        earlier = split.earlier(path.name)
        key: object = path
        number = 0
        if volume:
            key, number = (path.parent, volume.stem, volume.old), volume.number
        elif numbered:
            key, number = (path.parent, numbered[0]), numbered[1]
        elif earlier:
            key, number = (path.parent, "zip", earlier[0]), earlier[1]
        elif path.suffix.lower() == ".zip" and (path.parent, path.stem) in split_zips:
            key = (path.parent, "zip", path.stem)  # the ".zip" is where reading starts
        if key not in first or number < first[key][0]:
            first[key] = number, path
    return [path for _, path in first.values()]


def clean(report: Report) -> bool:
    return report.ok and not report.problems


def suggested_archive(
    sources: Sequence[tuple[Path, bool]], folder: str, creatable: Sequence[Format]
) -> Path:
    """Where WinRAR would put (path, is a folder) sources: named after one, else the folder."""
    if len(sources) == 1:
        only, is_dir = sources[0]
        stem = only.name if is_dir else only.stem
    else:
        stem = os.path.basename(folder) or "archive"
    suffix = creatable[0].suffix if creatable else RAR.suffix
    return Path(folder, f"{stem}{suffix}")


def clashes(options: CreateOptions, listing: ArchiveListing) -> list[tuple[str, str]]:
    """Blocking. (path, stored name) of the source files that are in the archive already."""
    present = {entry.path for entry in listing.entries if not entry.is_dir}
    sources = find_sources(options)
    found = []
    for path in sources.items:
        if os.path.isdir(path) and not os.path.islink(path):
            continue
        # Only masks that name files are applied here; the engine reads the others.
        if any(
            fnmatchcase(os.path.basename(path), mask)
            for mask in options.exclude
            if "/" not in mask and "[" not in mask
        ):
            continue
        name = stored_as(path, sources.base, options.path_mode, options.into)
        if name in present:
            found.append((path, name))
    return found


def takes_files(name: str) -> bool:
    """Whether an archive of this name can be added to once it exists."""
    found = by_name(name)
    return found is None or bool(found.choices & Choice.UPDATE)


class Flows:
    def __init__(self, window: MainWindow) -> None:
        self.w = window
        # Volumes found lacking by a job, until its report is shown. Appended by the
        # worker thread.
        self.missing: list[str] = []
        self.choose_dialog: QDialog | None = None  # which files to replace
        self.deciding = False  # whether to delete an extracted archive
        self._after_deciding: list[Callable[[], object]] = []

    def on_set(self, archive: Path, call: Callable[[Path], Report]) -> Report:
        """Runs in the worker: ``call`` on the first volume of the set, and if that
        fails note which volume is not there."""
        start = volumes.first(archive)
        try:
            report = call(start)
        except ArchiveError as error:
            self._note_missing(start, error.kind)
            raise
        if not clean(report):
            self._note_missing(start, report.worst)
        return report

    def _note_missing(self, archive: Path, kind: ErrorKind | None) -> None:
        if kind is ErrorKind.CANCELLED:
            return
        name = volumes.missing_for(archive, reported=kind is ErrorKind.OPEN)
        if name and name not in self.missing:
            self.missing.append(name)

    # Add

    def add_files(self) -> None:
        w = self.w
        if w.add_dialog is not None:
            return
        if w.in_archive:
            dialog = QFileDialog(w, w.tr("Select files to add"), w.cwd)
            dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
            dialog.filesSelected.connect(lambda names: self.add_to_open_archive(names))
            w.file_dialog = dialog
            dialog.open()
        else:
            entries = [n for n in w._selected() if isinstance(n, DiskEntry)]
            if not entries:
                return
            found = [(Path(e.path), e.is_dir) for e in entries]
            self.add_new(found, w.cwd)

    def add_new(
        self,
        found: list[tuple[Path, bool]],
        folder: str,
        abandoned: Callable[[], object] | None = None,
        beside_sources: bool = False,
    ) -> None:
        """The Add window for a new archive of (path, is a folder) sources.

        ``beside_sources``: never suggest one of the sources themselves.
        """
        w = self.w
        values = SettingsStore().load()
        formats, level = w._backend.creatable, None
        if not ProfileStore().default:
            chosen = values["level"]
            level = chosen if isinstance(chosen, int) else None  # the store allows only int
            formats = tuple(sorted(formats, key=lambda f: f.name != values["format"]))
        sources = [path for path, _ in found]

        def show(fixed: str) -> None:
            if w.add_dialog is not None:
                return
            target = suggested_archive(found, folder, formats)
            if fixed:
                target = Path(fixed, target.name)
            while beside_sources and target in sources:  # never add an archive to itself
                bare = stem(target.name)
                target = target.with_name(f"{bare}_new{target.name[len(bare) :]}")
            self._show_add(target, sources, existing=False, abandoned=abandoned, level=level)

        self._with_folder(str(values["add_folder"]), show)

    def _with_folder(self, folder: str, then: Callable[[str], None]) -> None:
        """``then`` gets the fixed folder if it is there, else "". At once if none is set."""
        if not folder:
            then("")
            return
        waiting = [True]

        def answer(there: object) -> None:
            if waiting:
                waiting.clear()
                then(folder if there is True else "")

        # Not os.path.isdir: that would be asked in this thread.
        self.w.background.run(lambda: stat.S_ISDIR(os.stat(folder).st_mode), answer)
        QTimer.singleShot(FOLDER_WAIT_MS, self.w, lambda: answer(False))

    def paste_into_archive(self, sources: list[Path], folder: str) -> None:
        """Into the folder of the open archive that the list shows."""
        w = self.w
        if w.in_archive and w.add_dialog is None:
            self._show_add(Path(w.archive), sources, existing=True, into=folder)

    def add_to_open_archive(self, names: list[str]) -> None:
        w = self.w
        if names and w.in_archive:
            self._show_add(Path(w.archive), [Path(n) for n in names], existing=True)

    def confirm_existing(
        self, name: str, go: Callable[[], object], abandoned: Callable[[], object] | None = None
    ) -> None:
        """Ask before adding to an archive that is already there."""
        w = self.w
        text = w.tr(
            "{name} already exists. Your files will be added to it, and stored files "
            "may be replaced. Continue?"
        ).format(name=escape_text(name))
        box = w._ask(w.tr("Archive exists"), text, go)
        if abandoned is not None:

            def finished(_: int) -> None:
                clicked = box.clickedButton()
                if clicked is None or box.buttonRole(clicked) != QMessageBox.ButtonRole.YesRole:
                    abandoned()

            box.finished.connect(finished)

    def refuse_existing(self, name: str, abandoned: Callable[[], object] | None = None) -> None:
        """Say that this archive is there already and its format cannot be added to."""
        w = self.w
        found = by_name(name)
        text = w.tr(
            "{name} already exists, and files cannot be added to a {format} archive. "
            "Choose another name."
        ).format(name=escape_text(name), format=found.name if found else "")
        w._tell(w.tr("Archive exists"), text)
        if abandoned is not None and w.message is not None:
            # Only when read: giving up may close the window.
            w.message.finished.connect(lambda _: abandoned())

    def _show_add(
        self,
        archive: Path,
        sources: list[Path],
        existing: bool,
        into: str = "",
        abandoned: Callable[[], object] | None = None,
        level: int | None = None,
    ) -> None:
        w = self.w
        can = w._backend.capabilities
        formats = w._backend.creatable
        if existing and w.listing is not None:
            # The listing knows better than the name what an existing archive is.
            own = tuple(f for f in formats if f.name == w.listing.format_name)
            formats = own or formats
        dialog = AddDialog(
            archive,
            sources,
            w.cwd,
            bool(can & Capability.RECOVERY_RECORD),
            existing,
            w,
            bool(can & Capability.RECOVERY_VOLUMES),
            bool(can & Capability.EDIT),
            formats,
        )
        w.add_dialog = dialog
        if level is not None:
            dialog.level.setCurrentIndex(dialog.level.findData(level))
        hidden = existing and w.listing is not None and w.listing.headers_encrypted
        secret = w._password if hidden else None

        def finished(result: int) -> None:
            w.add_dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                if abandoned is not None:
                    abandoned()
                return
            lock, to_trash = dialog.lock_archive, dialog.trash_sources

            def prepare() -> tuple[list[CreateOptions], list[str]]:
                jobs = dialog_jobs
                taken = [o.archive.name for o in jobs if not existing and o.archive.exists()]
                return jobs, taken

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
                    self._ask_existing(
                        jobs,
                        lambda replacing: self._create(jobs, lock, to_trash, replacing),
                        abandoned,
                    )

                # "Ask before overwrite" has its own question about what is there.
                asks = all(job.update_mode is UpdateMode.ASK for job in jobs)
                if not taken or (asks and all(takes_files(name) for name in taken)):
                    go()
                elif all(takes_files(name) for name in taken):
                    self.confirm_existing(taken[0], go, abandoned)
                else:
                    name = next(n for n in taken if not takes_files(n))
                    self.refuse_existing(name, abandoned)

            w.background.run(prepare, ready)

        dialog.finished.connect(finished)
        dialog.open()

    # Ask before overwrite

    def _ask_existing(
        self,
        jobs: list[CreateOptions],
        then: Callable[[dict[Path, list[str]]], None],
        abandoned: Callable[[], object] | None,
        replacing: dict[Path, list[str]] | None = None,
        password: str | None = None,
    ) -> None:
        """Turn every "ask before overwrite" into a mode an engine knows, one job at a
        time, then call ``then`` with the files to replace in a second step."""
        w = self.w
        chosen = {} if replacing is None else replacing
        job = next((j for j in jobs if j.update_mode is UpdateMode.ASK), None)
        if job is None:
            then(chosen)
            return
        secret = password or job.password

        def give_up() -> None:
            if abandoned is not None:
                abandoned()

        def decided(mode: UpdateMode, files: list[str] | None = None) -> None:
            job.update_mode = mode
            if files:
                chosen[job.archive] = files
            self._ask_existing(jobs, then, abandoned, chosen)

        def look() -> object:
            try:
                if not os.path.lexists(job.archive):
                    return None, []
                listing = w._backend.list_archive(job.archive, secret)
                return listing, clashes(job, listing)
            except (ArchiveError, OSError) as error:
                return error

        def looked(found: object) -> None:
            if isinstance(found, tuple):
                listing, existing = found
                if listing is not None and listing.headers_encrypted and secret:
                    job.password, job.encrypt_names = secret, True
                if existing:
                    self._ask_overwrite(job.archive.name, existing, decided, give_up)
                elif job.exclude:
                    # Were a mask misread here, nothing must be replaced unasked.
                    decided(UpdateMode.SKIP_EXISTING)
                else:
                    decided(UpdateMode.ADD_REPLACE)
                return
            kind = found.kind if isinstance(found, ArchiveError) else ErrorKind.OPEN
            if kind in (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD):

                def answer(given: str | None) -> None:
                    if given is None:
                        give_up()
                    else:
                        self._ask_existing(jobs, then, abandoned, chosen, given)

                wrong = kind is ErrorKind.WRONG_PASSWORD
                w._ask_job_password(job.archive.name, wrong, answer)
                return
            text = f"{escape_text(job.archive.name)}: {error_text(kind)}"
            w._tell(w.tr("Problems"), text)
            if abandoned is not None and w.message is not None:
                w.message.finished.connect(lambda _: give_up())

        w.background.run(look, looked)

    def _ask_overwrite(
        self,
        archive: str,
        existing: list[tuple[str, str]],
        decided: Callable[..., None],
        give_up: Callable[[], None],
    ) -> None:
        """``existing`` are (path, stored name) of files that the archive has already."""
        w = self.w
        listed = [escape_text(name) for _, name in existing[:_NAMED]]
        if len(existing) > _NAMED:
            listed.append(w.tr("…and {count} more").format(count=len(existing) - _NAMED))
        box = QMessageBox(w)
        box.setWindowTitle(w.tr("Ask before overwrite"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        text = w.tr("These files are already in {name}:").format(name=escape_text(archive))
        box.setText(text + "\n\n" + "\n".join(listed))
        role = QMessageBox.ButtonRole.ActionRole
        replace_all = box.addButton(w.tr("Replace all"), role)
        skip_all = box.addButton(w.tr("Skip all"), role)
        choose = box.addButton(w.tr("Choose…"), role)
        cancel = box.addButton(w.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)

        def finished(_: int) -> None:
            clicked = box.clickedButton()
            if clicked is replace_all:
                decided(UpdateMode.ADD_REPLACE)
            elif clicked is skip_all:
                decided(UpdateMode.SKIP_EXISTING)
            elif clicked is choose:
                self._choose_overwrite(existing, decided, give_up)
            else:
                give_up()

        box.finished.connect(finished)
        w.message = box
        box.open()

    def _choose_overwrite(
        self,
        existing: list[tuple[str, str]],
        decided: Callable[..., None],
        give_up: Callable[[], None],
    ) -> None:
        w = self.w
        dialog = QDialog(w)
        dialog.setWindowTitle(w.tr("Files to replace"))
        files = QListWidget()
        for _, name in existing:
            item = QListWidgetItem(escape_text(name), files)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(files)
        layout.addWidget(buttons)
        dialog.resize(520, 360)
        dialog.files = files  # type: ignore[attr-defined]
        self.choose_dialog = dialog

        def finished(result: int) -> None:
            self.choose_dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                give_up()
                return
            ticked = [
                path
                for row, (path, _) in enumerate(existing)
                if files.item(row).checkState() == Qt.CheckState.Checked
            ]
            if len(ticked) == len(existing):
                decided(UpdateMode.ADD_REPLACE)
            else:
                decided(UpdateMode.SKIP_EXISTING, ticked)

        dialog.finished.connect(finished)
        dialog.open()

    def _create(
        self,
        jobs: list[CreateOptions],
        lock: bool,
        to_trash: bool,
        replacing: dict[Path, list[str]] | None = None,
    ) -> None:
        """``replacing``: by archive, files to add again after the existing were skipped."""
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
                files = (replacing or {}).get(options.archive)
                if files and not control.cancel.is_set():
                    again = replace(
                        options, update_mode=UpdateMode.ADD_REPLACE, members=files, comment=None
                    )
                    more = w._backend.create(again, progress, control)
                    report = Report(
                        report.files_done + more.files_done,
                        report.files_skipped + more.files_skipped,
                        report.problems + more.problems,
                        report.worst or more.worst,
                    )
                if not clean(report) or control.cancel.is_set():
                    return report
                if lock:
                    w._backend.lock(options.archive, password, progress, control)
                if to_trash:
                    archive = options.archive.resolve()
                    if any(archive.is_relative_to(s.resolve()) for s in options.sources):
                        report.problems.append(
                            w.tr("nothing was moved to the trash: the archive is among the files")
                        )
                    else:
                        report.problems += trash(options.sources)
                    if report.problems:
                        report.worst = report.worst or w._warning_kind
                return report

            name = options.archive.name
            title = w.tr("Creating archive {name}").format(name=name)
            return Task(title, name, run, options.password, options.archive)

        w._start("create", [task(o) for o in jobs])

    # Extract

    def _base(self) -> str:
        w = self.w
        return w.folder.path if w.in_archive else ""

    def extract_to(
        self,
        archives: list[Path] | None = None,
        abandoned: Callable[[], object] | None = None,
    ) -> None:
        """``archives`` given: all of each. Else what is selected in the window."""
        w = self.w
        entries, base = None, ""
        if archives is None:
            archives = w._archives()
            entries, base = w._entries(), self._base()
        if not archives or w.extract_dialog is not None:
            return
        chosen = archives

        def show(fixed: str) -> None:
            if w.extract_dialog is None:
                self._show_extract(chosen, entries, base, fixed, abandoned)

        self._with_folder(str(SettingsStore().load()["extract_folder"]), show)

    def _show_extract(
        self,
        archives: list[Path],
        entries: list[str] | None,
        base: str,
        fixed: str,
        abandoned: Callable[[], object] | None,
    ) -> None:
        w = self.w
        several = len(archives) > 1
        destination = Path(fixed) if fixed else archives[0].parent
        if not several:
            destination /= default_name(archives[0])
        dialog = ExtractDialog(str(destination), w, several, entries is not None)
        w.extract_dialog = dialog

        def finished(result: int) -> None:
            w.extract_dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted:
                if abandoned is not None:
                    abandoned()
                return
            jobs = [dialog.options(a, entries, base) for a in archives]
            show_done = dialog.show_folder.isChecked()
            self._extract(jobs, show_done, dialog.trash_archive, dialog.ask_delete)

        dialog.finished.connect(finished)
        dialog.open()

    def extract_now(self, archives: list[Path] | None = None, here: bool = False) -> None:
        """Without questions: beside each archive (``here``), or in a folder named after it."""
        w = self.w
        entries, base = None, ""
        if archives is None:
            archives = w._archives()
            entries, base = w._entries(), self._base()
        jobs = [
            ExtractOptions(
                a,
                a.parent if here else a.parent / default_name(a),
                entries,
                path_mode=PathMode.RELATIVE,
                base=base,
            )
            for a in archives
        ]
        self._extract(jobs, show_folder=False, to_trash=False)

    def _extract(
        self, jobs: list[ExtractOptions], show_folder: bool, to_trash: bool, ask: bool = False
    ) -> None:
        w = self.w
        whole: list[tuple[str, list[Path]]] = []  # archive name, its files
        masks = SettingsStore().load()["skip_masks"]
        excluded: list[int] = []
        for job in jobs:  # now, not when a queued job starts: the window may have moved
            job.skip_masks = list(masks) if isinstance(masks, list) else []
            job.name_encoding = w.encoding_of(job.archive)

        def task(options: ExtractOptions) -> Task:
            def run(
                password: str | None,
                progress: ProgressCallback,
                control: JobControl,
                on_conflict: ConflictCallback,
            ) -> Report:
                w._require_archive(options.archive)
                options.password = password

                def extract(start: Path) -> Report:
                    options.archive = start
                    return w._backend.extract(options, progress, control, on_conflict)

                report = self.on_set(options.archive, extract)
                excluded.append(report.excluded)
                if (
                    (to_trash or ask)
                    and clean(report)
                    and not report.files_skipped
                    and options.entries is None
                    and not control.cancel.is_set()
                ):
                    if ask:
                        whole.append((options.archive.name, volume_set(options.archive)))
                    else:
                        report.problems += trash(volume_set(options.archive))
                        if report.problems:
                            report.worst = w._warning_kind
                return report

            name = options.archive.name
            title = w.tr("Extracting from {name}").format(name=name)
            return Task(title, name, run, target=options.archive)

        if not jobs:
            return
        show = jobs[0].destination if show_folder else None

        def done(outcome: Outcome) -> None:
            if sum(excluded):
                text = w.tr("{count} files were skipped by the Security settings.")
                w._tell(w.tr("Extract"), text.format(count=sum(excluded)))
            if whole and outcome.ok and not outcome.problems:
                self._ask_delete(whole)

        then = done if ask or jobs[0].skip_masks else None
        tasks = [task(o) for o in jobs]
        w._start_reading("extract", tasks, jobs[0].entries, then, show=show)

    def _ask_delete(self, sets: list[tuple[str, list[Path]]]) -> None:
        """The archives go to the trash if the user says so, never further."""
        w = self.w
        if len(sets) > 1:
            text = w.tr("Delete the {count} extracted archives (and their volumes) now?")
        elif len(sets[0][1]) > 1:
            text = w.tr("Delete {name} and its volumes now?")
        else:
            text = w.tr("Delete {name} now?")
        text = text.format(name=escape_text(sets[0][0]), count=len(sets))
        box = QMessageBox(w)
        box.setWindowTitle(w.tr("Delete archive"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text + "\n\n" + w.tr("It will be moved to the trash."))
        yes = box.addButton(w.tr("Delete"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(w.tr("Keep"), QMessageBox.ButtonRole.RejectRole))
        files = [path for _, paths in sets for path in paths]
        self.deciding = True

        def settle() -> None:
            self.deciding = False
            waiting, self._after_deciding = self._after_deciding, []
            for then in waiting:
                then()

        def trashed(failed: object) -> None:
            if w.in_archive and Path(w.archive) in files and not Path(w.archive).exists():
                w.open_path(Path(w.archive).parent)  # it is gone from under the window
            else:
                w._relist()
            if failed:
                problem = w.tr("Some items could not be moved to the trash.")
                details = failed if isinstance(failed, list) else []
                w._tell(w.tr("Delete"), problem, "\n".join(escape_text(f) for f in details))
                if w.message is not None:
                    w.message.finished.connect(lambda _: settle())
                    return
            settle()

        def finished(_: int) -> None:
            if box.clickedButton() is yes:
                w.background.run(lambda: trash(files), trashed)
            else:
                settle()

        box.finished.connect(finished)
        w.message = box
        box.open()

    def after_deciding(self, then: Callable[[], object]) -> bool:
        """True if a question about an archive is open; ``then`` runs when it is done."""
        if self.deciding:
            self._after_deciding.append(then)
        return self.deciding
