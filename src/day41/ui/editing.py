"""View, open, delete, rename, comment, lock and copy: the commands on single items."""

from __future__ import annotations

import os
import re
import shutil
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QFile, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from day41.backends.base import Capability
from day41.core.disk import DiskEntry
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    CreateOptions,
    ExtractOptions,
    JobControl,
    Overwrite,
    PathMode,
    ProgressCallback,
    Report,
)
from day41.core.tree import Node
from day41.ui.add_dialog import CommentEdit
from day41.ui.dialogs import _ok_cancel, _plain
from day41.ui.entry_model import escape_text, format_size
from day41.ui.jobs import Outcome, Task
from day41.ui.messages import error_text
from day41.ui.tempstore import TempStore
from day41.ui.viewer import ViewerDialog, read_content

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

OPEN_LIMIT = 512 * 1024 * 1024
WATCH_MS = 2000
_NAMED = 10
_PROGRAMS = re.compile(
    r"\.(desktop|sh|bash|zsh|py|pyw|pl|rb|js|jar|run|bin|appimage|exe|msi|bat|cmd|com|scr|vbs|ps1)$",
    re.IGNORECASE,
)

Work = Callable[[str | None, ProgressCallback, JobControl], Report]


def looks_runnable(path: Path) -> bool:
    """Blocking. Programs and scripts, by name, permission or first bytes."""
    if _PROGRAMS.search(path.name) or path.stat().st_mode & 0o111:
        return True
    with path.open("rb") as stream:
        head = stream.read(4)
    return head.startswith((b"#!", b"\x7fELF", b"MZ"))


def clean_path(stored: str) -> bool:
    """Safe to rebuild under a folder of our own."""
    return all(part not in ("", ".", "..") for part in stored.split("/"))


def trash(paths: list[Path]) -> list[str]:
    """Blocking. Returns what could not be moved to the trash."""
    failed = []
    for path in paths:
        moved = QFile.moveToTrash(str(path))
        if not (moved[0] if isinstance(moved, tuple) else moved):
            text = QCoreApplication.translate("editing", "could not move to the trash: {path}")
            failed.append(text.format(path=path))
    return failed


def remove(paths: list[Path]) -> list[str]:
    """Blocking. For good. Links are removed themselves, never what they point to.
    Returns what could not be removed."""
    failed: list[str] = []

    def note(function: object, path: str, error: BaseException) -> None:
        failed.append(path)

    for path in paths:
        try:
            if stat.S_ISDIR(os.lstat(path).st_mode):
                shutil.rmtree(path, onexc=note)
            else:
                os.unlink(path)
        except OSError:
            failed.append(str(path))
    return failed


def copy_file(source: Path, target: Path) -> None:
    """Blocking. The target is replaced only by a complete copy."""
    if target.exists() and target.samefile(source):
        return
    part = target.with_name(f".{target.name[:100]}.day41-part")
    try:
        with source.open("rb") as read, part.open("xb") as write:
            shutil.copyfileobj(read, write)
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


@dataclass
class Opened:
    """A file taken out of an archive for another program."""

    path: Path
    archive: Path
    stored: str
    stamp: tuple[int, int]
    seen: tuple[int, int]
    unsaved: bool = field(default=False, kw_only=True)  # changed, and not yet put back
    # Whether its archive could take it back; another one may be open by then.
    updatable: bool = field(default=True, kw_only=True)
    # How it came out, so that it goes back in no less protected.
    password: str | None = field(default=None, repr=False)
    encrypt_names: bool = False
    # Stored path: permissions and time of the file and the folders above it.
    kin: dict[str, tuple[int | None, int | None]] = field(default_factory=dict)


def unix_mode(attributes: str) -> int | None:
    """The permission bits of "-rwxr-x---", or None for anything else."""
    if re.fullmatch(r"[-d][-r][-w][-xsS][-r][-w][-xsS][-r][-w][-xtT]", attributes) is None:
        return None
    return sum(1 << (8 - n) for n, c in enumerate(attributes[1:]) if c not in "-ST")


def _stamp(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_mtime_ns, info.st_size


class NameDialog(QDialog):
    def __init__(self, name: str, parent: MainWindow) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Rename"))
        self.edit = QLineEdit(escape_text(name))
        self._name, self._shown = name, self.edit.text()
        self.edit.selectAll()
        self.error = _plain("")
        layout = QVBoxLayout(self)
        layout.addWidget(_plain(self.tr("New name:")))
        layout.addWidget(self.edit)
        layout.addWidget(self.error)
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(380)

    def value(self) -> str:
        return self._name if self.edit.text() == self._shown else self.edit.text()

    def accept(self) -> None:
        value = self.value()
        if value in ("", ".", "..") or "/" in value or "\0" in value:
            self.error.setText(self.tr("A name cannot be empty or contain a slash."))
        else:
            super().accept()


class Editing(QObject):
    def __init__(self, window: MainWindow, store: TempStore) -> None:
        super().__init__(window)
        self.w = window
        self.store = store
        self.opened: list[Opened] = []
        self.viewer: ViewerDialog | None = None
        self.name_dialog: NameDialog | None = None
        self.comment_dialog: QDialog | None = None
        self._asking = False
        self.timer = QTimer(self)
        self.timer.setInterval(WATCH_MS)
        self.timer.timeout.connect(self.check_changes)

    # View and open

    def _one_file(self) -> Node | DiskEntry | None:
        nodes = self.w._selected()
        if len(nodes) == 1 and not nodes[0].is_dir:
            return nodes[0]
        return None

    def view(self) -> None:
        node = self._one_file()
        if isinstance(node, DiskEntry):
            self._show(node.name, Path(node.path))
        elif node is not None:
            self._take_out(node, "view", lambda path, _: self._show(node.name, path))

    def open_entry(self, node: Node) -> None:
        """Extract to a private folder and hand to the desktop."""
        self._take_out(node, "open", self._open)

    def _take_out(self, node: Node, kind: str, then: Callable[[Path, str], None]) -> None:
        w = self.w
        if node.entry is None or w.jobs.busy:
            return
        if node.entry.size > OPEN_LIMIT or node.entry.link_target is not None:
            w._tell(
                w.tr("Not opened"),
                w.tr("Links, and files over {limit}, must be extracted first.").format(
                    limit=format_size(OPEN_LIMIT)
                ),
            )
            return
        stored = node.entry.path
        archive = Path(w.archive)
        updatable = bool(w.can() & w._update_capability)
        made: list[Path] = []
        used: list[str | None] = []
        hidden = w.listing is not None and w.listing.headers_encrypted
        encoding = w.encoding_of(archive)
        kin = {
            entry.path: (unix_mode(entry.attributes), entry.mtime_ns)
            for entry in (w.listing.entries if w.listing is not None else [])
            if stored == entry.path or (entry.is_dir and stored.startswith(entry.path + "/"))
        }

        def run(
            password: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            folder = self.store.new_folder()
            options = ExtractOptions(
                archive,
                folder,
                [stored],
                Overwrite.REPLACE,
                password=password,
                path_mode=PathMode.FULL,
                restore_linux_metadata=False,
                name_encoding=encoding,
            )
            report = w._backend.extract(options, progress, control, on_conflict)
            found = [
                Path(top, name)
                for top, _, names in os.walk(folder)
                for name in names
                if stat.S_ISREG(os.lstat(os.path.join(top, name)).st_mode)
            ]
            if len(found) != 1:
                raise ArchiveError(ErrorKind.READ, "the file did not come out")
            found[0].chmod(0o600)  # never executable
            made.append(found[0])
            used.append(password)
            return report

        def done(outcome: Outcome) -> None:
            if not (outcome.ok and made):
                return
            if kind == "open":
                stamp = _stamp(made[0])
                self.opened.append(
                    Opened(
                        made[0],
                        archive,
                        stored,
                        stamp,
                        stamp,
                        used[0],
                        hidden,
                        kin,
                        updatable=updatable,
                    )
                )
                self.timer.start()
            then(made[0], stored)

        title = w.tr("Opening {name}").format(name=node.name)
        w._start_reading(kind, [Task(title, archive.name, run, target=archive)], [stored], done)

    def _show(self, name: str, path: Path) -> None:
        def loaded(content: object) -> None:
            if isinstance(content, Exception):
                self.w._tell(self.w.tr("View"), self.w.tr("The file could not be read."))
                return
            self.viewer = ViewerDialog(name, content, self.w)  # type: ignore[arg-type]
            self.viewer.open()

        self.w.background.run(lambda: read_content(path), loaded)

    def _open(self, path: Path, stored: str) -> None:
        w = self.w

        def launch() -> None:
            w._opener(DiskEntry(path.name, str(path), False))

        if looks_runnable(path):
            w._ask(
                w.tr("This may run a program"),
                w.tr(
                    "{name} is a program, script or launcher from an archive. Opening it "
                    "can harm your computer. Open it anyway?"
                ).format(name=escape_text(path.name)),
                launch,
            )
        else:
            launch()

    def check_changes(self, settle: bool = True) -> bool:
        """Offer to put a changed file back. True if a question was opened."""
        w = self.w
        if self._asking or w.jobs.busy:
            return False
        for item in self.opened:
            try:
                now = _stamp(item.path)
            except OSError:  # being saved, or removed
                continue
            if item.unsaved and now == item.stamp and not settle:
                item.unsaved = False  # this is the last question about it
                self._offer_copy(item)
                return True
            stable, item.seen = now == item.seen, now
            if now == item.stamp or (settle and not stable) or not clean_path(item.stored):
                continue
            item.stamp = now
            if not item.updatable:
                self._offer_copy(item)
                return True
            self._asking = True
            text = w.tr("{name} was changed. Update it in the archive {archive}?").format(
                name=escape_text(item.path.name), archive=escape_text(item.archive.name)
            )
            box = w._ask(w.tr("File changed"), text, partial(self._put_back, item))
            box.finished.connect(self._answered)
            return True
        return False

    def _answered(self, _: int) -> None:
        self._asking = False

    def _offer_copy(self, item: Opened) -> None:
        """The change is only in our private folder, which goes away with the window."""
        w = self.w
        self._asking = True

        def choose() -> None:
            item.unsaved = True  # until a copy is really saved
            dialog = QFileDialog(w, w.tr("Save the changed file as"), str(item.archive.parent))
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dialog.selectFile(item.path.name)
            dialog.fileSelected.connect(lambda name: self._keep_copy(item, Path(name)))
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            w.file_dialog = dialog
            dialog.open()

        text = w.tr(
            "Your changes to {name} are not in the archive {archive}. Save the changed file "
            "somewhere else? Otherwise the changes are lost when Day 41 is closed."
        ).format(name=escape_text(item.path.name), archive=escape_text(item.archive.name))
        box = w._ask(w.tr("Changes not saved"), text, choose, w.tr("&Save as…"))
        box.finished.connect(self._answered)

    def _keep_copy(self, item: Opened, target: Path) -> None:
        stamp = item.stamp

        def done(error: object) -> None:
            if isinstance(error, Exception):
                self.w._tell(
                    self.w.tr("Changes not saved"), self.w.tr("The copy could not be saved.")
                )
            elif item.stamp == stamp:
                item.unsaved = False

        self.w.background.run(lambda: copy_file(item.path, target), done)

    def _put_back(self, item: Opened) -> None:
        w = self.w
        item.unsaved = True

        def finished(outcome: Outcome) -> None:
            if outcome.ok:
                item.unsaved = False
                return
            report = w.message
            if report is not None and report.isVisible():
                report.finished.connect(lambda _: self._offer_copy(item))
            else:
                self._offer_copy(item)

        def run(
            secret: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            w._require_archive(item.archive)  # it would be created anew if it were gone
            # A clean copy: editors leave backup files that must not be added.
            staging = self.store.new_folder()
            target = staging / item.stored
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item.path, target)
            # Adding also stores the folders above, which must not change. Deepest first.
            for stored in sorted(item.kin, key=len, reverse=True):
                mode, mtime = item.kin[stored]
                path = staging / stored
                if mtime is not None and stored != item.stored:
                    os.utime(path, ns=(mtime, mtime))
                if mode is not None:
                    # Still readable for us, or it could not be packed.
                    path.chmod(mode | (0o500 if path.is_dir() else 0o400))
            options = CreateOptions(
                item.archive,
                [staging / item.stored.split("/")[0]],
                password=secret,
                encrypt_names=item.encrypt_names,
            )
            return w._backend.create(options, progress, control)

        title = w.tr("Updating {name}").format(name=item.archive.name)
        task = Task(title, item.archive.name, run, item.password, item.archive)
        w._start("update", [task], finished)

    # Delete, rename, comment, lock

    def _edit(
        self, kind: str, title: str, work: Work, path: Path | None = None, secret: str | None = None
    ) -> None:
        """On the open archive, or on ``path`` with its ``secret``."""
        w = self.w
        archive = path or Path(w.archive)
        password = secret if path else w._password

        def run(
            password: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            return work(password, progress, control)

        task = Task(f"{title} {archive.name}", archive.name, run, password, archive)
        w._start(kind, [task])

    def delete(self) -> None:
        w = self.w
        nodes = w._selected()
        if not nodes or w.jobs.busy:
            return
        names = [escape_text(n.name) + ("/" if n.is_dir else "") for n in nodes[:_NAMED]]
        if len(nodes) > _NAMED:
            names.append(w.tr("…and {count} more").format(count=len(nodes) - _NAMED))
        listed = "\n".join(names)
        if w.in_archive:
            archive = Path(w.archive)
            entries = w._stored_paths([n for n in nodes if isinstance(n, Node)])

            def work(p: str | None, progress: ProgressCallback, c: JobControl) -> Report:
                return w._backend.delete(archive, entries, p, progress, c)

            text = w.tr("Delete these from the archive? This cannot be undone.")
            w._ask(
                w.tr("Delete"),
                f"{text}\n\n{listed}",
                lambda: self._edit("delete", w.tr("Deleting from"), work),
            )
        else:
            paths = [Path(n.path) for n in nodes if isinstance(n, DiskEntry)]
            text = w.tr("Move these to the trash?")
            w._ask(w.tr("Delete"), f"{text}\n\n{listed}", lambda: self._disk_job(paths))

    def delete_permanently(self) -> None:
        """Shift+Del. In an archive it is the same as Del: entries never go to a trash."""
        w = self.w
        if w.in_archive:
            self.delete()
            return
        nodes = w._selected()
        if not nodes or w.jobs.busy:
            return
        paths = [Path(n.path) for n in nodes if isinstance(n, DiskEntry)]
        names = [escape_text(n.name) + ("/" if n.is_dir else "") for n in nodes[:_NAMED]]
        if len(nodes) > _NAMED:
            names.append(w.tr("…and {count} more").format(count=len(nodes) - _NAMED))
        if len(paths) == 1:
            text = w.tr("Delete 1 item permanently? It will not go to the trash.")
        else:
            text = w.tr("Delete {count} items permanently? They will not go to the trash.")
        box = QMessageBox(w)
        box.setWindowTitle(w.tr("Delete permanently"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text.format(count=len(paths)) + "\n\n" + "\n".join(names))
        yes = box.addButton(w.tr("Delete permanently"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(w.tr("Cancel"), QMessageBox.ButtonRole.RejectRole))

        def finished(_: int) -> None:
            if box.clickedButton() is yes:
                self._remove_job(paths)

        box.finished.connect(finished)
        w.message = box
        box.open()

    def _remove_job(self, paths: list[Path]) -> None:
        w = self.w

        def done(result: object) -> None:
            failed = result if isinstance(result, list) else [str(p) for p in paths]
            if failed:
                w._tell(
                    w.tr("Delete"),
                    w.tr("Some items could not be deleted."),
                    "\n".join(escape_text(f) for f in failed[:50]),
                )
            removed = len(paths) - sum(os.path.lexists(p) for p in paths)
            w.status_after = (
                w.tr("1 item was permanently deleted")
                if removed == 1
                else w.tr("{count} items were permanently deleted").format(count=removed)
            )
            w._relist()

        w.background.run(lambda: remove(paths), done)

    def _disk_job(self, paths: list[Path]) -> None:
        def done(failed: object) -> None:
            if failed:
                problem = self.w.tr("Some items could not be moved to the trash.")
                self.w._tell(self.w.tr("Delete"), problem)
            self.w._relist()

        self.w.background.run(lambda: trash(paths), done)

    def rename(self) -> None:
        w = self.w
        nodes = w._selected()
        if len(nodes) != 1 or w.jobs.busy:
            return
        node = nodes[0]
        dialog = NameDialog(node.name, w)
        self.name_dialog = dialog

        def finished(result: int) -> None:
            self.name_dialog = None
            dialog.deleteLater()
            new = dialog.value()
            if result != QDialog.DialogCode.Accepted or new == node.name:
                return
            if isinstance(node, DiskEntry):
                self._rename_on_disk(Path(node.path), new)
                return
            # Flat view and the filter show files from other folders than the current one.
            siblings = (node.parent or w.folder).children
            if any(n.name == new for n in siblings):
                w._tell(w.tr("Rename"), w.tr("That name is already taken."))
                return
            archive = Path(w.archive)
            old = node.entry.path if node.entry else node.path
            head = old.rstrip("/").rpartition("/")[0]
            target = f"{head}/{new}" if head else new

            def work(p: str | None, progress: ProgressCallback, c: JobControl) -> Report:
                return w._backend.rename(archive, old, target, p, progress, c)

            self._edit("rename", w.tr("Renaming in"), work)

        dialog.finished.connect(finished)
        dialog.open()

    def _rename_on_disk(self, path: Path, new: str) -> None:
        target = path.with_name(new)

        def rename() -> None:
            if os.path.lexists(target):  # never replace anything
                raise FileExistsError(str(target))
            os.rename(path, target)

        def done(error: object) -> None:
            if isinstance(error, Exception):
                self.w._tell(self.w.tr("Rename"), self.w.tr("The item could not be renamed."))
            self.w._relist()

        self.w.background.run(rename, done)

    def comment_target(self) -> Path | None:
        """The one archive selected on disk that may take a comment, judged by name."""
        nodes = self.w._selected()
        if self.w.in_archive or len(nodes) != 1:
            return None
        node = nodes[0]
        if not isinstance(node, DiskEntry) or node.is_dir:
            return None
        return Path(node.path) if node.name.lower().endswith((".rar", ".zip")) else None

    def comment(self) -> None:
        w = self.w
        if w.jobs.busy:
            return
        if not w.in_archive:
            target = self.comment_target()
            if target is not None:
                self._read_comment(target, None)
        elif w.listing is not None:
            self._comment_dialog(Path(w.archive), w.listing.comment, w._password)

    def _read_comment(self, archive: Path, password: str | None) -> None:
        """The comment of an archive that is not open."""
        w = self.w
        folder = w.cwd

        def look() -> object:
            try:
                return w._backend.list_archive(archive, password)
            except ArchiveError as error:
                return error

        def looked(found: object) -> None:
            if w.in_archive or w.cwd != folder or self.comment_dialog is not None:
                return  # the user has gone on to something else
            title = w.tr("Archive comment")
            if isinstance(found, ArchiveListing):
                if found.locked:
                    w._tell(title, error_text(ErrorKind.LOCKED))
                elif not w._backend.abilities(found.format_name) & Capability.COMMENT:
                    w._tell(title, w.tr("This archive cannot be given a comment."))
                else:
                    self._comment_dialog(archive, found.comment, password)
                return
            kind = found.kind if isinstance(found, ArchiveError) else ErrorKind.READ
            if kind in (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD):

                def answer(given: str | None) -> None:
                    if given is not None:
                        self._read_comment(archive, given)

                wrong = kind is ErrorKind.WRONG_PASSWORD
                w._ask_job_password(archive.name, wrong, answer)
            else:
                w._tell(title, f"{escape_text(archive.name)}: {error_text(kind)}")

        w.background.run(look, looked)

    def _comment_dialog(self, archive: Path, old: str, password: str | None) -> None:
        w = self.w
        dialog = QDialog(w)
        dialog.setWindowTitle(w.tr("Archive comment"))
        editor = CommentEdit(old)
        layout = QVBoxLayout(dialog)
        layout.addWidget(editor)
        layout.addWidget(_ok_cancel(dialog))
        dialog.resize(520, 360)
        dialog.editor = editor  # type: ignore[attr-defined]
        self.comment_dialog = dialog

        def finished(result: int) -> None:
            self.comment_dialog = None
            dialog.deleteLater()
            text = editor.text()
            if result != QDialog.DialogCode.Accepted or text == old:
                return

            def work(p: str | None, progress: ProgressCallback, c: JobControl) -> Report:
                return w._backend.set_comment(archive, text, p, progress, c)

            self._edit("comment", w.tr("Writing the comment of"), work, archive, password)

        dialog.finished.connect(finished)
        dialog.open()

    def lock(self) -> None:
        w = self.w
        if w.listing is None or w.jobs.busy:
            return
        archive = Path(w.archive)

        def work(p: str | None, progress: ProgressCallback, c: JobControl) -> Report:
            return w._backend.lock(archive, p, progress, c)

        w._ask(
            w.tr("Lock archive"),
            w.tr(
                "A locked archive can never be changed again: nothing can be added, deleted "
                "or renamed. This cannot be undone. Lock {name}?"
            ).format(name=escape_text(archive.name)),
            lambda: self._edit("lock", w.tr("Locking"), work),
        )

    def save_copy(self) -> None:
        w = self.w
        if not w.in_archive:
            return
        dialog = QFileDialog(w, w.tr("Save archive copy as"), w.cwd)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.selectFile(Path(w.archive).name)
        dialog.fileSelected.connect(lambda name: self.copy_to(Path(name)))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w.file_dialog = dialog
        dialog.open()

    def copy_to(self, target: Path) -> None:
        source = Path(self.w.archive)

        def done(error: object) -> None:
            if isinstance(error, Exception):
                self.w._tell(
                    self.w.tr("Save archive copy"), self.w.tr("The copy could not be saved.")
                )

        self.w.background.run(lambda: copy_file(source, target), done)
