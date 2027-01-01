import fcntl
import os
import stat
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QFile, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from test_commands import Fake, done, load, select

from day41.backends.base import Capability
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    ExtractMode,
    PathMode,
    Report,
    UpdateMode,
)
from day41.ui import add_dialog, editing, language
from day41.ui.add_dialog import AddDialog, date_text
from day41.ui.dialogs import ExtractDialog
from day41.ui.flows import volume_set
from day41.ui.main_window import MainWindow
from day41.ui.tempstore import TempStore
from day41.ui.viewer import VIEW_LIMIT, Content, ViewerDialog

COMMENT = "<b>bold</b>\u202e\nsecond"
STORED = ["a.txt", "run.sh", "sub/deep.txt"]


class Editor(Fake):
    capabilities = Fake.capabilities | Capability.EDIT | Capability.COMMENT | Capability.LOCK

    def __init__(self) -> None:
        super().__init__()
        self.locked = False

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        entries = [ArchiveEntry(p, size=5) for p in STORED]
        return ArchiveListing(archive, "RAR", entries, comment=COMMENT, locked=self.locked)

    def create(self, options, progress, control):  # type: ignore[no-untyped-def]
        files = [
            str(p.relative_to(s.parent))
            for s in options.sources
            for p in ([s] if s.is_file() else s.rglob("*"))
            if p.is_file()
        ]
        self.calls.append(("create", (options, files)))
        return self.report

    def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        self.calls.append(("extract", options))
        for stored in options.entries or []:
            target = options.destination / stored
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("hello")
        return self.report

    def delete(self, archive, entries, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("delete", entries))
        return Report()

    def rename(self, archive, old, new, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("rename", (old, new)))
        return Report()

    def set_comment(self, archive, comment, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("comment", comment))
        self.calls.append(("commented", (archive, password)))
        return Report()

    def lock(self, archive, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("lock", archive.name))
        return Report()


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    disk = tmp_path / "disk"
    disk.mkdir()
    (disk / "a.rar").write_bytes(b"rar")
    (disk / "n.txt").write_text("note")
    opened: list[object] = []
    backend = Editor()
    win = MainWindow(backend, opener=opened.append, temp_root=tmp_path / "temp")
    win.backend, win.opened_files, win.disk = backend, opened, disk
    qtbot.addWidget(win)
    win.show()
    load(qtbot, win, disk)
    yield win
    win.editing.opened.clear()
    win.wait_for_jobs(5)
    win.temp.close()


def inside(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, window.disk / "a.rar")


def calls(window, kind):  # type: ignore[no-untyped-def]
    return [value for name, value in window.backend.calls if name == kind]


def settle(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    done(qtbot, window)
    window.wait_for_jobs()
    qtbot.wait(30)


def yes(window) -> None:  # type: ignore[no-untyped-def]
    window.message.buttons()
    button = next(b for b in window.message.buttons() if "Yes" in b.text().replace("&", ""))
    button.click()


def test_toolbar_order_and_comment_pane(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    names = [a.iconText() for a in window.toolbar.actions() if not a.isSeparator()]
    assert names == [
        "Add",
        "Extract To",
        "Test",
        "View",
        "Delete",
        "Find",
        "Wizard",
        "Info",
        "Repair",
    ]
    assert window.comment_pane.isHidden()
    inside(qtbot, window)
    assert window.comment_pane.toPlainText() == "<b>bold</b>\\u202e\nsecond"


def test_open_archived_file_and_update(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    window.navigate(window.tree.find("sub"))
    window.view.setCurrentIndex(window.model.index(window.model.row_of("deep.txt"), 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(window.opened_files), timeout=5000)
    path = Path(window.opened_files[0].path)
    session = path.parents[2]
    assert stat.S_IMODE(session.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not window.editing.check_changes(settle=False)
    path.write_text("changed text")
    (path.parent / "deep.txt~").write_text("backup")
    assert window.editing.check_changes(settle=False)
    assert "changed" in window.message.text()
    yes(window)
    qtbot.waitUntil(lambda: bool(calls(window, "create")), timeout=5000)
    settle(qtbot, window)
    options, files = calls(window, "create")[0]
    assert files == ["sub/deep.txt"] and options.update_mode is UpdateMode.ADD_REPLACE
    window.editing.opened.clear()
    window.close()
    assert not session.exists()


def test_update_keeps_password_after_leaving(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    window._password = "s3cret"
    window.view.setCurrentIndex(window.model.index(window.model.row_of("a.txt"), 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(window.opened_files), timeout=5000)
    assert "s3cret" not in repr(window.editing.opened)
    load(qtbot, window, window.disk)
    Path(window.opened_files[0].path).write_text("changed text")
    assert window.editing.check_changes(settle=False)
    yes(window)
    qtbot.waitUntil(lambda: bool(calls(window, "create")), timeout=5000)
    settle(qtbot, window)
    assert calls(window, "create")[0][0].password == "s3cret"


def test_program_needs_confirmation(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    window.view.setCurrentIndex(window.model.index(window.model.row_of("run.sh"), 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert "program" in window.message.text() and not window.opened_files
    window.message.reject()
    assert not window.opened_files


def test_view_on_disk_and_archive(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    select(window, "n.txt")
    window.view_action.trigger()
    qtbot.waitUntil(lambda: window.editing.viewer is not None, timeout=5000)
    assert window.editing.viewer.text.toPlainText() == "note"
    window.editing.viewer.close()
    window.editing.viewer = None
    inside(qtbot, window)
    select(window, "a.txt")
    window.view_action.trigger()
    qtbot.waitUntil(lambda: window.editing.viewer is not None, timeout=5000)
    assert window.editing.viewer.text.toPlainText() == "hello"


def test_viewer_hex_and_limit(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = ViewerDialog("x", Content(b"\0<b>", VIEW_LIMIT * 3))
    qtbot.addWidget(dialog)
    assert dialog.as_hex.isChecked() and "00 3c 62 3e" in dialog.text.toPlainText()
    assert "not shown" in dialog.note.text()
    dialog.as_text.setChecked(True)
    assert dialog.text.toPlainText() == "\\u0000<b>"


def test_delete_rename_comment_lock(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    select(window, "sub")
    window.delete_action.trigger()
    assert "sub/" in window.message.text()
    yes(window)
    qtbot.waitUntil(lambda: bool(calls(window, "delete")), timeout=5000)
    settle(qtbot, window)
    assert calls(window, "delete") == [["sub/deep.txt"]]
    select(window, "a.txt")
    window.rename_action.trigger()
    dialog = window.editing.name_dialog
    dialog.edit.setText("x/y")
    dialog.accept()
    assert dialog.error.text()
    dialog.edit.setText("b.txt")
    dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "rename")), timeout=5000)
    settle(qtbot, window)
    assert calls(window, "rename") == [("a.txt", "b.txt")]
    window.comment_action.trigger()
    source = window.disk / "n.txt"
    editor = window.editing.comment_dialog.editor
    editor.load(str(source))
    qtbot.waitUntil(lambda: editor.text() == "note", timeout=5000)
    window.editing.comment_dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "comment")), timeout=5000)
    settle(qtbot, window)
    window.lock_action.trigger()
    assert "cannot be undone" in window.message.text() and not calls(window, "lock")
    yes(window)
    qtbot.waitUntil(lambda: bool(calls(window, "lock")), timeout=5000)
    settle(qtbot, window)
    window.backend.locked = True
    inside(qtbot, window)
    select(window, "a.txt")
    assert window.view_action.isEnabled()
    for action in (window.delete_action, window.rename_action, window.lock_action):
        assert not action.isEnabled()
    shortcuts = [a.shortcut().toString() for a in window.edit_actions]
    assert shortcuts == ["Alt+V", "Del", "F2", "Alt+M", "Alt+L"]


def test_disk_rename_and_trash(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    select(window, "n.txt")
    window.rename_action.trigger()
    window.editing.name_dialog.edit.setText("a.rar")
    window.editing.name_dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert (window.disk / "a.rar").read_bytes() == b"rar"
    window.message.accept()
    window.message = None
    moved: list[str] = []
    monkeypatch.setattr(QFile, "moveToTrash", lambda path: moved.append(path) or True)
    settle(qtbot, window)
    select(window, "n.txt")
    window.delete_action.trigger()
    yes(window)
    qtbot.waitUntil(lambda: moved == [str(window.disk / "n.txt")], timeout=5000)
    settle(qtbot, window)


def test_save_copy(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    window.editing.copy_to(tmp_path / "copy.rar")
    qtbot.waitUntil(lambda: (tmp_path / "copy.rar").exists(), timeout=5000)
    assert (tmp_path / "copy.rar").read_bytes() == b"rar"
    assert not list(tmp_path.glob(".*day41-part"))


def test_sweep_spares_running_instances(tmp_path) -> None:  # type: ignore[no-untyped-def]
    live, stale = TempStore(tmp_path), tmp_path / "session-old"
    inside_live = live.new_folder()
    stale.mkdir()
    (stale / ".lock").touch()
    (tmp_path / "unrelated").mkdir()
    TempStore(tmp_path).sweep()
    assert inside_live.exists() and not stale.exists() and (tmp_path / "unrelated").exists()
    lock = open(inside_live.parent / ".lock")
    with pytest.raises(BlockingIOError):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    live.close()


def test_sweep_during_setup(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    real, swept = fcntl.flock, []

    def sweep_first(*args) -> None:  # type: ignore[no-untyped-def]
        if not swept:
            swept.append(True)
            TempStore(tmp_path).sweep()  # another instance, just before we lock
        real(*args)

    monkeypatch.setattr(fcntl, "flock", sweep_first)
    store = TempStore(tmp_path)
    assert store.new_folder().exists() and swept
    store.close()


def test_add_dialog_all_options(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    sources = [tmp_path / "x.txt", tmp_path / "y.txt"]
    dialog = AddDialog(tmp_path / "n.rar", sources, str(tmp_path), lockable=True)
    qtbot.addWidget(dialog)
    tabs = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
    assert tabs == ["General", "Advanced", "Options", "Files", "Backup", "Time", "Comment"]
    plain = dialog.options()
    assert plain.after is AfterArchiving.KEEP and plain.comment is None
    assert not plain.follow_symlinks and plain.store_mtime and not plain.keep_linux_metadata
    dialog.delete.setChecked(True)
    assert dialog.trash_sources and dialog.options().after is AfterArchiving.KEEP
    dialog.delete_mode.setCurrentIndex(2)
    assert dialog.options().after is AfterArchiving.WIPE
    dialog.exclude.setText("*.tmp; *.o")
    assert not dialog.delete.isEnabled() and not dialog.delete.isChecked()
    dialog.exclude.clear()
    for index in range(1, 6):
        dialog.mode.setCurrentIndex(index)
        assert not dialog.delete.isEnabled()
    dialog.store_only.setText("*.jpg")
    dialog.paths.setCurrentIndex(2)
    dialog.quick.setCurrentIndex(2)
    dialog.threads.setValue(4)
    for box in (dialog.blake2, dialog.identical, dialog.hard_links, dialog.owner):
        box.setChecked(True)
    for box in (dialog.ctime, dialog.atime, dialog.preserve, dialog.newer, dialog.older):
        box.setChecked(True)
    for box in (dialog.versions, dialog.metadata, dialog.each):
        box.setChecked(True)
    dialog.links.setChecked(False)
    dialog.comment.edit.setPlainText("hi")
    options = dialog.options()
    assert options.exclude == [] and options.store_only == ["*.jpg"]
    assert options.path_mode is PathMode.NONE and options.quick_open is False
    assert (options.threads, options.keep_versions, options.comment) == (4, 0, "hi")
    assert options.blake2 and options.identical_as_references and options.hard_links
    assert options.store_owner and options.follow_symlinks and options.keep_linux_metadata
    assert options.store_ctime and options.store_atime and options.preserve_atime
    assert options.newer_than_ns == options.older_than_ns and options.newer_than_ns
    assert options.update_mode is UpdateMode.SYNCHRONIZE
    jobs = dialog.all_options()
    assert [(j.archive.name, j.sources) for j in jobs] == [
        ("x.rar", [sources[0]]),
        ("y.rar", [sources[1]]),
    ]
    dialog.each.setChecked(False)
    dialog.by_mask.setChecked(True)
    dialog.mask_edit.setText("-YYYY")
    name = f"n-{dialog.now.year}.rar"
    assert dialog.options().archive.name == name and name in dialog.preview.text()
    assert date_text("YYYYMMDD-HHMM{x}", datetime(2026, 3, 4, 5, 6)) == "20260304-0506x"


@pytest.mark.parametrize("found", [True, False])
def test_metadata_line(qtbot, tmp_path, monkeypatch, found) -> None:  # type: ignore[no-untyped-def]
    finding = add_dialog.MetadataFinding(attributes=12 if found else 0)
    seen: list[object] = []

    def fake(sources, cancel):  # type: ignore[no-untyped-def]
        seen.append(cancel)
        return finding

    monkeypatch.setattr(add_dialog, "find_metadata", fake)
    dialog = AddDialog(tmp_path / "n.rar", [tmp_path], str(tmp_path))
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    dialog._background.wait(5)
    qtbot.wait(50)
    assert dialog.found.isVisible() is found and not dialog.metadata.isChecked()
    assert ("12 with tags" in dialog.found.text()) is found
    dialog.reject()
    assert seen[0].is_set()


@pytest.mark.parametrize("excluded", [False, True])
def test_trash_after_archiving(qtbot, window, monkeypatch, excluded) -> None:  # type: ignore[no-untyped-def]
    moved: list[str] = []
    monkeypatch.setattr(editing.QFile, "moveToTrash", lambda p: moved.append(p) or True)
    if excluded:
        window.backend.report = Report(problems=["skipped one"])
    select(window, "n.txt")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None, timeout=5000)
    window.add_dialog.delete.setChecked(True)
    window.add_dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "create")), timeout=5000)
    settle(qtbot, window)
    assert moved == ([] if excluded else [str(window.disk / "n.txt")])


def test_extract_options(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    archive = tmp_path / "a.part1.rar"
    dialog = ExtractDialog(str(tmp_path), several=True)
    qtbot.addWidget(dialog)
    plain = dialog.options(archive, None, "sub")
    assert (plain.path_mode, plain.base, plain.mode) == (PathMode.RELATIVE, "sub", ExtractMode.ALL)
    assert plain.restore_mtime and plain.restore_linux_metadata and not plain.delete_archive
    dialog.paths.button(PathMode.NONE.value).setChecked(True)
    dialog.subfolders.setChecked(True)
    dialog.owner.setChecked(True)
    dialog.delete.button(2).setChecked(True)
    options = dialog.options(archive, None, "sub")
    assert (options.base, options.destination) == ("", tmp_path / "a")
    assert options.restore_owner and options.delete_archive
    dialog.mode.button(ExtractMode.FRESHEN.value).setChecked(True)
    assert not dialog.delete.button(2).isEnabled()
    assert not dialog.options(archive, None).delete_archive
    for name in ("a.part1.rar", "a.part2.rar", "ab.part1.rar"):
        (tmp_path / name).touch()
    assert [p.name for p in volume_set(archive)] == ["a.part1.rar", "a.part2.rar"]
    assert os.path.exists(tmp_path / "ab.part1.rar")


def failed_update(qtbot, window) -> Path:  # type: ignore[no-untyped-def]
    """Change an opened file, and let putting it back fail."""
    inside(qtbot, window)
    window.view.setCurrentIndex(window.model.index(window.model.row_of("a.txt"), 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(window.opened_files), timeout=5000)
    done(qtbot, window)
    path = Path(window.opened_files[0].path)
    path.write_text("changed text")
    window._backend.report = Report(worst=ErrorKind.WRITE)
    assert window.editing.check_changes(settle=False)
    yes(window)
    qtbot.waitUntil(lambda: window.message.windowTitle() == "Problems", timeout=5000)
    window.message.accept()
    assert "not in the archive" in window.message.text()
    return path


def save_as(window) -> None:  # type: ignore[no-untyped-def]
    next(b for b in window.message.buttons() if "Save" in b.text()).click()


def test_failed_update_can_be_saved_elsewhere(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = failed_update(qtbot, window)
    save_as(window)
    assert window.file_dialog is not None
    window.file_dialog.reject()  # changed their mind: the change must still be there
    assert not window.close() and path.exists()
    save_as(window)
    target = tmp_path / "kept.txt"
    window.file_dialog.fileSelected.emit(str(target))
    window.file_dialog.reject()
    qtbot.waitUntil(lambda: not window.editing.opened[0].unsaved, timeout=5000)
    assert target.read_text() == "changed text"
    assert window.close()


def test_failed_update_is_asked_about_once_more_on_close(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    path = failed_update(qtbot, window)
    window.message.reject()
    assert not window.editing.check_changes()  # the timer does not nag
    assert not window.close()
    assert "not in the archive" in window.message.text() and path.exists()
    window.message.reject()
    assert window.close()


def test_separate_archives_get_separate_names(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    names = ["a.txt", "a.jpg", "b.rar", "c.txt"]
    for name in names:
        (tmp_path / name).touch()
    dialog = AddDialog(tmp_path / "x.rar", [tmp_path / n for n in names], str(tmp_path))
    qtbot.addWidget(dialog)
    dialog.each.setChecked(True)
    jobs = dialog.all_options()
    assert [j.archive.name for j in jobs] == ["a.rar", "a.jpg.rar", "b.rar.rar", "c.rar"]


def test_all_volumes_selected_is_one_archive(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    names = [f"v.part{n}.rar" for n in (1, 2, 3)]
    for name in names:
        (window.disk / name).touch()
    load(qtbot, window, window.disk)
    select(window, *names)
    assert window._archives() == [window.disk / names[0]]


def drop(window, *paths: Path) -> None:  # type: ignore[no-untyped-def]
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    copy, left = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton
    none = Qt.KeyboardModifier.NoModifier
    window.dropEvent(QDropEvent(QPointF(1, 1), copy, data, left, none))


def test_files_dropped_on_an_open_archive_are_added(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    window.navigate(window.tree.find("sub"))
    drop(window, window.disk / "n.txt")
    qtbot.waitUntil(lambda: window.add_dialog is not None, timeout=5000)
    assert window.add_dialog.existing
    window.add_dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "create")), timeout=5000)
    settle(qtbot, window)
    options, files = calls(window, "create")[0]
    assert files == ["n.txt"] and options.into == "sub"
    assert options.archive == window.disk / "a.rar"


def test_archive_dropped_on_an_open_archive_is_opened(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    (window.disk / "b.rar").write_bytes(b"rar")
    inside(qtbot, window)
    drop(window, window.disk / "b.rar")
    qtbot.waitUntil(lambda: window.archive.endswith("b.rar"), timeout=5000)
    assert window.add_dialog is None


def test_locked_archive_cannot_be_added_to(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    inside(qtbot, window)
    assert window.add_action.isEnabled()
    window.backend.locked = True
    inside(qtbot, window)
    assert not window.add_action.isEnabled() and window.extract_action.isEnabled()
    drop(window, window.disk / "n.txt")
    qtbot.waitUntil(window.notice.isVisible, timeout=5000)
    assert "locked" in window.notice_label.text() and window.add_dialog is None


def test_one_is_not_plural(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, window.disk)
    assert window.totals.text().startswith("2 files, ")
    assert window.totals.text().endswith("| 0 folders")
    inside(qtbot, window)
    assert window.totals.text().endswith("| 1 folder")
    select(window, "a.txt")
    assert window.status.text().startswith("1 selected")
    window.search.setText("deep")
    window.run_search()
    assert window.status.text() == "1 match"
    assert window.totals.text().startswith("1 file, ")


def test_every_tab_is_visible(qtbot, qapp, tmp_path) -> None:  # type: ignore[no-untyped-def]
    translator = language.SwedishTranslator(qapp)
    qapp.installTranslator(translator)
    try:
        dialog = AddDialog(tmp_path / "x.rar", [], str(tmp_path))
        qtbot.addWidget(dialog)
    finally:
        qapp.removeTranslator(translator)
    assert dialog.tabs.tabText(6) == "Kommentar"
    dialog.resize(dialog.minimumSize())
    dialog.show()
    bar = dialog.tabs.tabBar()
    assert bar.sizeHint().width() <= dialog.tabs.width()


def test_a_change_in_a_format_that_cannot_be_updated(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """It is offered as a copy, never lost without a word."""
    reading = Capability.LIST | Capability.EXTRACT | Capability.TEST
    monkeypatch.setattr(type(window._backend), "abilities", lambda *_: reading)
    inside(qtbot, window)
    window.view.setCurrentIndex(window.model.index(window.model.row_of("a.txt"), 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: bool(window.opened_files), timeout=5000)
    done(qtbot, window)
    Path(window.opened_files[0].path).write_text("changed text")
    assert window.editing.check_changes(settle=False)
    assert "not in the archive" in window.message.text()


def test_long_range_search_follows_method_and_dictionary(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = AddDialog(tmp_path / "n.rar", [tmp_path / "x.txt"], str(tmp_path))
    qtbot.addWidget(dialog)
    assert dialog.options().long_range is None
    for index, wanted in ((1, True), (2, False)):
        dialog.long_range.setCurrentIndex(index)
        assert dialog.options().long_range is wanted
    dialog.level.setCurrentIndex(0)
    assert not dialog.long_range.isEnabled() and dialog.options().long_range is None
    dialog.level.setCurrentIndex(3)
    assert dialog.long_range.isEnabled()
    dialog.long_range.setCurrentIndex(1)
    dialog.dictionary.addItem("8 GB", 8 * 1024 * 1024)
    dialog.dictionary.setCurrentIndex(dialog.dictionary.count() - 1)
    assert not dialog.long_range.isEnabled() and dialog.long_range.currentIndex() == 0


def press(window, text: str) -> None:  # type: ignore[no-untyped-def]
    next(b for b in window.message.buttons() if b.text().replace("&", "") == text).click()


def test_delete_permanently(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_text("k")
    tree = window.disk / "tree"
    tree.mkdir()
    (tree / "f").write_text("f")
    (tree / "link").symlink_to(outside)
    (window.disk / "alias").symlink_to(outside)
    load(qtbot, window, window.disk)
    window.view.setFocus()
    select(window, "tree", "alias")
    qtbot.keyClick(window.view, Qt.Key.Key_Delete, Qt.KeyboardModifier.ShiftModifier)
    assert "2 items permanently" in window.message.text()
    press(window, "Cancel")
    assert tree.exists()
    window.remove_action.trigger()
    press(window, "Delete permanently")
    qtbot.waitUntil(lambda: "permanently deleted" in window.status.text(), timeout=5000)
    assert window.status.text().startswith("2 ")
    assert not tree.exists() and not (window.disk / "alias").is_symlink()
    assert (outside / "keep").read_text() == "k"
    inside(qtbot, window)
    select(window, "a.txt")
    window.remove_action.trigger()
    assert "from the archive" in window.message.text()


@pytest.mark.parametrize("answer", ["Delete", "Keep"])
def test_ask_to_delete_after_extracting(qtbot, window, monkeypatch, answer) -> None:  # type: ignore[no-untyped-def]
    moved: list[str] = []

    def move(path: str) -> bool:
        moved.append(path)
        Path(path).unlink()
        return True

    monkeypatch.setattr(QFile, "moveToTrash", move)
    select(window, "a.rar")
    window.extract_action.trigger()
    dialog = window.extract_dialog
    dialog.delete.button(3).setChecked(True)
    assert dialog.ask_delete and not dialog.trash_archive
    dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert "Delete a.rar now?" in window.message.text() and not moved
    assert window.flows.deciding
    press(window, answer)
    qtbot.waitUntil(lambda: not window.flows.deciding, timeout=5000)
    assert moved == ([str(window.disk / "a.rar")] if answer == "Delete" else [])


def test_no_question_after_problems(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.backend.report = Report(problems=["bad"])
    select(window, "a.rar")
    window.extract_action.trigger()
    window.extract_dialog.delete.button(3).setChecked(True)
    window.extract_dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "extract")), timeout=5000)
    settle(qtbot, window)
    assert not window.flows.deciding


def test_comment_without_opening(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    real = window.backend.list_archive

    def locked_list(archive, password=None):  # type: ignore[no-untyped-def]
        if password != "s3cret":
            raise ArchiveError(ErrorKind.PASSWORD_REQUIRED)
        return real(archive, password)

    monkeypatch.setattr(window.backend, "list_archive", locked_list)
    select(window, "n.txt")
    assert not window.comment_action.isEnabled()
    select(window, "a.rar")
    window.view.setFocus()
    qtbot.keyClick(window, Qt.Key.Key_M, Qt.KeyboardModifier.AltModifier)
    qtbot.waitUntil(lambda: window.password_dialog is not None, timeout=5000)
    window.password_dialog.edit.setText("s3cret")
    window.password_dialog.accept()
    qtbot.waitUntil(lambda: window.editing.comment_dialog is not None, timeout=5000)
    editor = window.editing.comment_dialog.editor
    assert editor.text() == COMMENT
    editor.edit.setPlainText("new")
    window.editing.comment_dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "commented")), timeout=5000)
    settle(qtbot, window)
    assert calls(window, "comment") == ["new"]
    assert calls(window, "commented") == [(window.disk / "a.rar", "s3cret")]
    assert not window.in_archive


def start_ask(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    """Add sub/ asking before overwrite, into an archive that holds its deep.txt."""
    for name in ("deep.txt", "other.txt"):
        (window.disk / "sub").mkdir(exist_ok=True)
        (window.disk / "sub" / name).write_text("x")
    load(qtbot, window, window.disk)
    select(window, "sub")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None, timeout=5000)
    dialog = window.add_dialog
    dialog.name.set_path(str(window.disk / "a.rar"))
    dialog.mode.setCurrentIndex(dialog.mode.findData(UpdateMode.ASK.value))
    dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)


@pytest.mark.parametrize("answer", ["Cancel", "Choose…"])
def test_ask_before_overwrite_steps(qtbot, window, answer) -> None:  # type: ignore[no-untyped-def]
    start_ask(qtbot, window)
    assert "sub/deep.txt" in window.message.text()
    press(window, answer)
    if answer == "Cancel":
        qtbot.wait(100)
        assert not calls(window, "create")
        return
    window.flows.choose_dialog.files.item(0).setCheckState(Qt.CheckState.Checked)
    window.flows.choose_dialog.accept()
    qtbot.waitUntil(lambda: bool(calls(window, "create")), timeout=5000)
    settle(qtbot, window)
    # The only clash was ticked, so one plain run does it.
    assert [o.update_mode for o, _ in calls(window, "create")] == [UpdateMode.ADD_REPLACE]


def test_ask_before_overwrite_two_steps(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        window.backend,
        "list_archive",
        lambda archive, password=None: ArchiveListing(
            archive, "RAR", [ArchiveEntry("sub/deep.txt"), ArchiveEntry("sub/other.txt")]
        ),
    )
    start_ask(qtbot, window)
    press(window, "Choose…")
    files = window.flows.choose_dialog.files
    picked = files.item(0).text()
    files.item(0).setCheckState(Qt.CheckState.Checked)
    window.flows.choose_dialog.accept()
    qtbot.waitUntil(lambda: len(calls(window, "create")) == 2, timeout=5000)
    settle(qtbot, window)
    first, second = (options for options, _ in calls(window, "create"))
    assert first.update_mode is UpdateMode.SKIP_EXISTING and first.members is None
    assert second.update_mode is UpdateMode.ADD_REPLACE
    assert second.members == [str(window.disk / picked)]


def test_ask_before_overwrite_unreadable(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def broken(archive, password=None):  # type: ignore[no-untyped-def]
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "no")

    monkeypatch.setattr(window.backend, "list_archive", broken)
    start_ask(qtbot, window)
    qtbot.wait(100)
    assert "a.rar" in window.message.text() and not calls(window, "create")


@pytest.mark.parametrize("mode", [UpdateMode.ASK, UpdateMode.ADD_REPLACE])
def test_one_question_about_an_existing_archive(qtbot, window, mode) -> None:  # type: ignore[no-untyped-def]
    asked: list[str] = []
    real = window._ask
    window._ask = lambda *args: asked.append(args[0]) or real(*args)
    (window.disk / "sub").mkdir()
    (window.disk / "sub" / "deep.txt").write_text("x")
    load(qtbot, window, window.disk)
    select(window, "sub")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None, timeout=5000)
    dialog = window.add_dialog
    dialog.name.set_path(str(window.disk / "a.rar"))
    dialog.mode.setCurrentIndex(dialog.mode.findData(mode.value))
    dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    if mode is UpdateMode.ASK:
        assert "already in" in window.message.text() and not asked
        press(window, "Skip all")
    else:
        assert "already exists" in window.message.text() and asked == ["Archive exists"]
        yes(window)
    qtbot.waitUntil(lambda: bool(calls(window, "create")), timeout=5000)
    settle(qtbot, window)
    assert len(calls(window, "create")) == 1 and len(asked) == (mode is UpdateMode.ADD_REPLACE)
