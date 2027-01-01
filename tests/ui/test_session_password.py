from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton
from test_commands import SECRET, Fake, done, load

from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.ui.jobs import Task
from day41.ui.main_window import MainWindow


class Locked(Fake):
    """Encrypted files; with ``hidden`` the names are encrypted too."""

    def __init__(self) -> None:
        super().__init__()
        self.hidden = False
        self.listed: list[str | None] = []

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        self.listed.append(password)
        if self.hidden and password != SECRET:
            kind = ErrorKind.WRONG_PASSWORD if password else ErrorKind.PASSWORD_REQUIRED
            raise ArchiveError(kind)
        entries = [ArchiveEntry("a.txt", size=1, encrypted=True)]
        return ArchiveListing(archive, "RAR", entries, headers_encrypted=self.hidden)


@pytest.fixture
def backend():  # type: ignore[no-untyped-def]
    return Locked()


@pytest.fixture
def window(qtbot, backend, tmp_path):  # type: ignore[no-untyped-def]
    for name in ("a.rar", "b.rar"):
        (tmp_path / name).write_bytes(b"x")
    win = MainWindow(backend)
    qtbot.addWidget(win)
    win.show()
    load(qtbot, win, tmp_path / "a.rar")
    yield win
    win.wait_for_jobs(5)


def enter(qtbot, window, password: str) -> None:  # type: ignore[no-untyped-def]
    window.password_action.trigger()
    dialog = window.session.dialog
    assert dialog is not None and dialog.edit.text() == ""
    dialog.edit.setText(password)
    dialog.accept()


def clear_button(dialog: QDialog) -> QPushButton:
    box = dialog.findChild(QDialogButtonBox)
    return next(b for b in box.findChildren(QPushButton) if b.text() == "&Clear")


def test_set_and_clear(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    key = window.session.key
    assert window.password_action.shortcut().toString() == "Ctrl+P" and not key.isVisible()
    enter(qtbot, window, SECRET)
    assert key.isVisible() and window._password == SECRET

    qtbot.mouseClick(key, Qt.MouseButton.LeftButton)
    dialog = window.session.dialog
    assert dialog is not None and dialog.edit.text() == ""
    assert "is set" in dialog.findChild(QLabel).text()
    assert not any(SECRET in label.text() for label in dialog.findChildren(QLabel))
    dialog.accept()  # nothing entered: nothing changes
    assert window._password == SECRET

    window.password_action.trigger()
    clear_button(window.session.dialog).click()
    assert window._password is None and not key.isVisible()


def test_relists_when_the_names_are_encrypted(qtbot, backend, window) -> None:  # type: ignore[no-untyped-def]
    backend.hidden = True
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.archive, password=SECRET)
    window.session.clear()
    backend.listed.clear()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        enter(qtbot, window, SECRET)
    assert backend.listed == [SECRET] and window.session.key.isVisible()


def test_opening_the_same_archive_again_uses_it(qtbot, backend, window) -> None:  # type: ignore[no-untyped-def]
    backend.hidden = True
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.archive, password=SECRET)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.archive)
    assert window.password_dialog is None and backend.listed[-1] == SECRET


def test_clear_also_forgets_the_copy_in_find(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    enter(qtbot, window, SECRET)
    window.show_find()
    find = window.find_dialog
    find.names.setText("a*")
    find.start()
    qtbot.waitUntil(lambda: not find.searching, timeout=5000)
    assert find.run.options.password == SECRET
    window.session.clear()
    assert find.run.options.password is None and find._password is None


def test_job_on_the_same_archive_needs_no_prompt(qtbot, backend, window) -> None:  # type: ignore[no-untyped-def]
    enter(qtbot, window, SECRET)
    window.extract_now_action.trigger()
    done(qtbot, window)
    assert window.password_dialog is None and backend.calls == [("extract", SECRET)]


@pytest.mark.parametrize("how", ["view", "copy"])
def test_view_and_copy_need_no_prompt(qtbot, backend, window, how: str) -> None:  # type: ignore[no-untyped-def]
    enter(qtbot, window, SECRET)
    window.view.setCurrentIndex(window.model.index(window.model.offset, 0))
    window.view.selectRow(window.model.offset)
    (window.view_action if how == "view" else window.copy_files_action).trigger()
    done(qtbot, window)
    assert window.password_dialog is None and backend.calls == [("extract", SECRET)]


def test_job_on_another_archive_does_not_get_it(qtbot, backend, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    enter(qtbot, window, SECRET)
    window.test_files([tmp_path / "b.rar"])
    done(qtbot, window)
    assert backend.calls == [("test", None)] and window._password == SECRET


def test_a_password_of_another_archive_is_not_taken_over(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    def run(password, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        if password != "other":
            raise ArchiveError(ErrorKind.PASSWORD_REQUIRED)
        return window._backend.report

    for password in (None, "other"):  # asked for, or carried along as when putting back
        task = Task("t", "b.rar", run, password, tmp_path / "b.rar")
        window._start("update", [task])
        if password is None:
            qtbot.waitUntil(lambda: window.password_dialog is not None, timeout=5000)
            window.password_dialog.edit.setText("other")
            window.password_dialog.accept()
        done(qtbot, window)
        assert window._password is None and not window.session.key.isVisible()


def test_a_queued_job_gets_the_password_set_later(qtbot, backend, window) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    enter(qtbot, window, SECRET)
    window.test_action.trigger()
    window.session.clear()
    window._start("test", [Task("t", "a.rar", backend_test(backend), target=Path(window.archive))])
    enter(qtbot, window, SECRET)
    backend.go.set()
    done(qtbot, window)
    qtbot.waitUntil(lambda: len(backend.calls) == 2, timeout=5000)
    done(qtbot, window)
    assert backend.calls == [("test", SECRET), ("test", SECRET)]


def backend_test(backend):  # type: ignore[no-untyped-def]
    def run(password, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        return backend.test(None, password, progress, control)

    return run


def test_clearing_during_a_job_stays_cleared(qtbot, backend, window) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    enter(qtbot, window, SECRET)
    window.test_action.trigger()
    window.session.clear()
    backend.go.set()
    done(qtbot, window)
    assert window._password is None


def test_a_password_that_worked_in_a_job_is_kept(qtbot, backend, window) -> None:  # type: ignore[no-untyped-def]
    backend.encrypted = True
    window.extract_now_action.trigger()
    for attempt in ("wrong", SECRET):
        qtbot.waitUntil(lambda: window.password_dialog is not None, timeout=5000)
        window.password_dialog.edit.setText(attempt)
        window.password_dialog.accept()
    done(qtbot, window)
    assert window._password == SECRET and window.session.key.isVisible()


def test_kept_for_the_same_archive_and_forgotten_for_another(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    enter(qtbot, window, SECRET)
    load(qtbot, window, tmp_path / "a.rar")
    assert window._password == SECRET
    load(qtbot, window, tmp_path / "b.rar")
    assert window._password is None and not window.session.key.isVisible()
    enter(qtbot, window, SECRET)
    load(qtbot, window, tmp_path)
    assert window._password is None and not window.password_action.isEnabled()


def test_it_is_written_to_no_file(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    enter(qtbot, window, SECRET)
    window.extract_now_action.trigger()
    done(qtbot, window)
    window.hidden_action.trigger()  # saves the settings
    window.close()
    window.wait_for_jobs(5)
    files = [p for p in (Path.home(), tmp_path) for p in p.rglob("*") if p.is_file()]
    names = {p.name for p in files}
    assert {"settings.json", "places.json"} <= names, names
    for path in files:
        assert SECRET.encode() not in path.read_bytes(), path
