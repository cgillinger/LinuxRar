import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox

from day41.backends.base import Capability
from day41.core.formats import RAR, Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import Conflict, Overwrite, Progress, Report, UpdateMode
from day41.license.api import LicenseState
from day41.ui.add_dialog import AddDialog
from day41.ui.dialogs import ExtractDialog, OverwriteDialog
from day41.ui.main_window import MainWindow, default_destination, stored_paths

SECRET = "hunter2-secret"
ENTRIES = [ArchiveEntry("a.txt", size=1), ArchiveEntry("sub/x//b.txt", size=2)]


class Fake:
    capabilities = (
        Capability.LIST
        | Capability.TEST
        | Capability.EXTRACT
        | Capability.CREATE
        | Capability.UPDATE
        | Capability.RECOVERY_RECORD
    )

    def abilities(self, format_name: str) -> Capability:
        return self.capabilities

    def forget_engine(self) -> None:
        pass

    def outdated_engine(self) -> tuple[int, int] | None:
        return None

    @property
    def creatable(self) -> tuple[Format, ...]:
        return (RAR,) if self.capabilities & Capability.CREATE else ()

    def __init__(self) -> None:
        self.go = threading.Event()
        self.go.set()
        self.encrypted = False
        self.conflicts = 0
        self.decisions: list[object] = []
        self.calls: list[tuple[str, object]] = []
        self.report = Report()
        self.burst = 0

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix == ".rar"

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        entries = ENTRIES
        if self.encrypted:
            entries = [ArchiveEntry("a.txt", size=1, encrypted=True)]
        return ArchiveListing(archive, "RAR", entries)

    def _work(self, progress, control):  # type: ignore[no-untyped-def]
        for i in range(self.burst):
            progress(Progress(f"file{i}", i % 100, i * 100 // self.burst))
            if i % 50 == 0:
                time.sleep(0.001)
        while not self.go.wait(0.01):
            if control.cancel.is_set():
                break
        if control.cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)

    def create(self, options, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("create", options))
        self._work(progress, control)
        return self.report

    def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        self.calls.append(("extract", options.password))
        if self.encrypted and options.password != SECRET:
            raise ArchiveError(ErrorKind.WRONG_PASSWORD)
        for i in range(self.conflicts):
            answer = on_conflict(Conflict(Path(f"/t/{i}"), 1, 0, 2, 0))
            self.decisions.append(answer)
            if answer is None:
                raise ArchiveError(ErrorKind.CANCELLED)
        self._work(progress, control)
        return self.report

    def test(self, archive, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("test", password))
        self._work(progress, control)
        return self.report


class License:
    def __init__(self, state: LicenseState) -> None:
        self.now = state
        self.accept = True

    def state(self) -> LicenseState:
        return self.now

    def import_key(self, source: Path) -> LicenseState:
        if not self.accept:
            raise ArchiveError(ErrorKind.USAGE, "not accepted")
        self.now = LicenseState(True, "Ada <b>")
        return self.now


@pytest.fixture
def backend():  # type: ignore[no-untyped-def]
    fake = Fake()
    yield fake
    fake.go.set()


@pytest.fixture
def opened() -> list[object]:
    return []


@pytest.fixture
def licence() -> License:
    return License(LicenseState(False, day=1))


@pytest.fixture
def window(qtbot, backend, licence, opened, tmp_path):  # type: ignore[no-untyped-def]
    for name in ("a.rar", "b.rar", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    win = MainWindow(backend, opener=opened.append, license_service=licence)
    qtbot.addWidget(win)
    win.show()
    load(qtbot, win, tmp_path)
    qtbot.waitUntil(lambda: win.license_state is not None)
    yield win
    backend.go.set()
    win.jobs.cancel()
    win.wait_for_jobs(5)


def load(qtbot, win, path) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(win.listing_finished, timeout=5000):
        win.open_path(path)


def select(win, *names: str) -> None:  # type: ignore[no-untyped-def]
    win.view.clearSelection()
    for name in names:
        win.view.selectionModel().select(
            win.model.index(win.model.row_of(name), 0),
            win.view.selectionModel().SelectionFlag.Select
            | win.view.selectionModel().SelectionFlag.Rows,
        )


def done(qtbot, win) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: not win.jobs.busy, timeout=5000)


def test_enablement(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert not any(a.isEnabled() for a in window.commands)
    select(window, "a.rar")
    assert all(a.isEnabled() for a in window.commands)
    load(qtbot, window, tmp_path / "a.rar")
    window.view.clearSelection()
    assert all(a.isEnabled() for a in window.commands)
    window._backend.capabilities = Capability.LIST
    window._update_commands()
    assert not any(a.isVisible() for a in window.commands)


def test_add_dialog_options(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dialog = AddDialog(tmp_path / "n.rar", [tmp_path / "n"], str(tmp_path))
    qtbot.addWidget(dialog)
    plain = dialog.options()
    assert (plain.archive, plain.level, plain.password) == (tmp_path / "n.rar", 3, None)
    assert plain.dictionary_bytes is None and plain.volume_bytes is None
    dialog.name.setText("other")
    dialog.level.setCurrentIndex(5)
    dialog.dictionary.setCurrentIndex(dialog.dictionary.findText("64 MB"))
    assert "estimate" in dialog.memory.text()
    dialog.volume.setText("1,5")
    dialog.mode.setCurrentIndex(1)
    for box in (dialog.solid, dialog.recovery, dialog.test):
        box.setChecked(True)
    dialog.password.setText(SECRET)
    dialog.accept()
    assert "do not match" in dialog.error.text() and not dialog.result()
    dialog.repeat.setText(SECRET)
    dialog.encrypt_names.setChecked(True)
    options = dialog.options()
    assert options.archive == tmp_path / "other.rar"
    assert (options.level, options.dictionary_bytes) == (5, 64 * 1024**2)
    assert options.volume_bytes == int(1.5 * 1024**2)
    assert options.update_mode is UpdateMode.ADD_UPDATE
    assert options.solid and options.test_after and options.encrypt_names
    assert options.recovery_percent == 3 and options.password == SECRET
    assert SECRET not in repr(options)
    dialog.volume.setText("lots")
    assert dialog.problem()


def test_extract_dialog(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "deep").mkdir()
    dialog = ExtractDialog(str(tmp_path / "deep" / "out"))
    qtbot.addWidget(dialog)

    def revealed() -> bool:
        item = dialog.tree.topLevelItem(0)
        for part in (tmp_path / "deep").parts[1:]:
            found = [item.child(i) for i in range(item.childCount())]
            item = next((c for c in found if c.text(0) == part), None)
            if item is None:
                return False
        return True

    qtbot.waitUntil(revealed, timeout=5000)
    archive = tmp_path / "a.rar"
    options = dialog.options(archive, ["x"])
    assert options.destination == tmp_path / "deep" / "out"
    assert (options.overwrite, options.keep_broken, options.entries) == (
        Overwrite.ASK,
        False,
        ["x"],
    )
    for mode in (Overwrite.REPLACE, Overwrite.SKIP, Overwrite.RENAME):
        dialog.overwrite.button(mode.value).setChecked(True)
        assert dialog.options(archive, None).overwrite is mode
    dialog.keep_broken.setChecked(True)
    assert dialog.options(archive, None).keep_broken


def test_default_destination_and_stored_paths(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert default_destination(Path("/d/x.part01.rar")) == Path("/d/x")
    assert default_destination(Path("/d/...rar")) == Path("/d/...rar.extracted")
    load(qtbot, window, tmp_path / "a.rar")
    folder = window.tree.find("sub")
    assert stored_paths([folder]) == ["sub/x//b.txt"]


@pytest.mark.parametrize(
    ("key", "action", "everything"),
    [
        ("yes", Overwrite.REPLACE, False),
        ("yes_all", Overwrite.REPLACE, True),
        ("rename", Overwrite.RENAME, False),
        ("rename_all", Overwrite.RENAME, True),
        ("no", Overwrite.SKIP, False),
        ("no_all", Overwrite.SKIP, True),
        ("cancel", None, False),
    ],
)
def test_overwrite_answers(qtbot, key, action, everything) -> None:  # type: ignore[no-untyped-def]
    dialog = OverwriteDialog(Conflict(Path("/t/a"), 1, 0, 2, 0))
    qtbot.addWidget(dialog)
    dialog.buttons[key].click()
    decision = dialog.decision
    assert (decision is None) if action is None else decision is not None
    if decision is not None:
        assert (decision.action, decision.apply_to_all) == (action, everything)


def answer(qtbot, window, key: str) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: window.jobs.overwrite_dialog is not None, timeout=5000)
    window.jobs.overwrite_dialog.buttons[key].click()


def test_conflicts_in_a_job_and_apply_to_all(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.conflicts = 3
    select(window, "a.rar", "b.rar")
    window.extract_now_action.trigger()
    answer(qtbot, window, "no")
    answer(qtbot, window, "yes_all")
    done(qtbot, window)
    actions = [d.action for d in backend.decisions]
    assert actions == [Overwrite.SKIP] + [Overwrite.REPLACE] * 5
    assert window.message is None  # silent success


@pytest.mark.parametrize("how", ["button", "cancel"])
def test_cancel_during_prompt(qtbot, window, backend, how) -> None:  # type: ignore[no-untyped-def]
    backend.conflicts = 2
    select(window, "a.rar")
    window.extract_now_action.trigger()
    qtbot.waitUntil(lambda: window.jobs.overwrite_dialog is not None, timeout=5000)
    if how == "button":
        window.jobs.overwrite_dialog.buttons["cancel"].click()
    else:
        window.jobs.window.cancel_button.click()
    done(qtbot, window)
    assert window.status.text() == "Cancelled"


def test_pause_background_cancel(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    select(window, "a.rar")
    window.test_action.trigger()
    assert window.test_action.isEnabled()  # a further job waits for this one
    progress = window.jobs.window
    progress.pause_button.click()
    assert window.jobs.control.paused and "Continue" in progress.pause_button.text()
    progress.pause_button.click()
    assert not window.jobs.control.paused
    progress.background_button.click()
    assert not progress.isVisible() and window.job_button.isVisible()
    window.job_button.click()
    assert progress.isVisible()
    progress.pause_button.click()
    progress.reject()
    done(qtbot, window)
    assert window.message is None and window.test_action.isEnabled()


def test_throttling(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.burst = 5000
    backend.go.clear()
    select(window, "a.rar")
    started = time.monotonic()
    window.test_action.trigger()
    qtbot.wait(400)
    updates = window.jobs.updates
    assert 1 <= updates <= (time.monotonic() - started) * 20 + 1
    backend.go.set()
    done(qtbot, window)
    assert window.message.text() == "No errors found"


def test_problems_are_listed(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.report = Report(problems=["bad <x>\x1b"], worst=ErrorKind.CHECKSUM)
    select(window, "a.rar")
    window.test_action.trigger()
    done(qtbot, window)
    assert "checksum" in window.message.text()
    assert window.message.detailedText() == "bad <x>\\u001b"


@pytest.mark.parametrize("confirm", [True, False])
def test_closing_during_job(qtbot, window, backend, confirm) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    select(window, "a.rar")
    window.test_action.trigger()
    window.close()
    assert window.isVisible()
    role = QMessageBox.ButtonRole.YesRole if confirm else QMessageBox.ButtonRole.NoRole
    button = next(b for b in window.message.buttons() if window.message.buttonRole(b) == role)
    button.click()
    if confirm:
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
        assert window.jobs.control.cancel.is_set()
    else:
        assert window.isVisible() and window.jobs.busy


def test_add_flow(qtbot, window, backend, tmp_path) -> None:  # type: ignore[no-untyped-def]
    select(window, "notes.txt")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None)
    assert window.add_dialog.archive_path() == tmp_path / "notes.rar"
    window.add_dialog.accept()
    qtbot.waitUntil(lambda: bool(backend.calls), timeout=5000)
    done(qtbot, window)
    assert backend.calls[0][1].sources == [tmp_path / "notes.txt"]


def test_add_warns_about_existing(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    select(window, "a.rar")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None)
    window.add_dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert "already exists" in window.message.text() and not backend.calls


def test_password_is_remembered_and_forgotten(qtbot, window, backend, tmp_path) -> None:  # type: ignore[no-untyped-def]
    backend.encrypted = True
    load(qtbot, window, tmp_path / "a.rar")
    window.extract_now_action.trigger()
    for attempt in ("wrong", SECRET):
        qtbot.waitUntil(lambda: window.password_dialog is not None, timeout=5000)
        window.password_dialog.edit.setText(attempt)
        window.password_dialog.accept()
    done(qtbot, window)
    window.test_action.trigger()
    done(qtbot, window)
    assert window.password_dialog is None
    assert backend.calls == [("extract", "wrong"), ("extract", SECRET), ("test", SECRET)]
    texts = [w.text() for w in window.findChildren(QLabel)] + [window.windowTitle()]
    assert not any(SECRET in t for t in texts)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.view.setCurrentIndex(window.model.index(0, 0))
        qtbot.keyClick(window.view, Qt.Key.Key_Return)
    assert window._password is None


@pytest.mark.parametrize(
    ("day", "suffix"),
    [(1, "day 1 of 40)"), (40, "day 40 of 40)"), (41, "evaluation period over)")],
)
def test_evaluation_days(qtbot, window, backend, licence, tmp_path, day, suffix) -> None:  # type: ignore[no-untyped-def]
    licence.now = LicenseState(False, day=day)
    select(window, "notes.txt")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None)  # never blocked
    window.add_dialog.reject()
    window.refresh_license(window.remind)
    qtbot.waitUntil(lambda: window.windowTitle().endswith(suffix))
    qtbot.wait(50)
    assert (window.message is not None) == (day > 40)
    if day > 40:
        assert "license" in window.message.text()
        window.message.reject()


def test_key_import(qtbot, window, licence, tmp_path) -> None:  # type: ignore[no-untyped-def]
    licence.accept = False
    window.import_key(tmp_path / "rarreg.key")
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert "did not accept" in window.message.text()
    assert "evaluation" in window.windowTitle()
    window.message.accept()
    window.message = None
    licence.accept = True
    window.import_key(tmp_path / "rarreg.key")
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert window.windowTitle() == "Day 41"
    window.show_about()
    texts = [w.text() for w in window.about_dialog.findChildren(QLabel)]
    assert "Registered to Ada <b>" in texts


def test_password_help(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dialog = AddDialog(tmp_path / "x.rar", [tmp_path], str(tmp_path))
    qtbot.addWidget(dialog)
    assert dialog.weak.isHidden()
    dialog.password.setText("abc123")
    dialog.repeat.setText("abc123")
    assert not dialog.weak.isHidden()
    assert dialog.problem() == ""  # a warning, never a block
    dialog.words.setValue(7)
    dialog.make.click()
    assert dialog.weak.isHidden() and dialog.show_password.isChecked()
    password = dialog.options().password
    assert password is not None and len(password.split(" ")) == 7
    assert dialog.problem() == ""


def test_copying_then_unknown_then_percent(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    select(window, "a.rar")
    window.test_action.trigger()
    jobs, shown = window.jobs, window.jobs.window

    def show(progress: Progress) -> None:
        jobs._latest = progress
        jobs._refresh()

    show(Progress(total_percent=40, copying=True))
    assert shown.current.text() == "Copying the archive" and shown.total_bar.value() == 40
    show(Progress(unknown=True))
    assert (shown.total_bar.minimum(), shown.total_bar.maximum()) == (0, 0)
    show(Progress("f", None, 7))
    assert shown.total_bar.maximum() == 100 and shown.total_bar.value() == 7
    # The end of the copy can be missed between two updates.
    show(Progress(total_percent=99, copying=True))
    show(Progress("f"))
    assert shown.total_bar.maximum() == 0
    backend.go.set()
    done(qtbot, window)


@pytest.mark.parametrize(
    ("kind", "said"),
    [
        (ErrorKind.ENGINE_MISSING, "once RAR is installed"),
        (ErrorKind.USAGE, "did not accept"),
        (ErrorKind.OPEN, "could not be read"),
        (ErrorKind.WRITE, "could not be saved"),
    ],
)
def test_key_not_imported_says_why(qtbot, window, licence, tmp_path, kind, said) -> None:  # type: ignore[no-untyped-def]
    def refuse(source: Path) -> LicenseState:
        raise ArchiveError(kind, "detail")

    licence.import_key = refuse
    window.import_key(tmp_path / "rarreg.key")
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert said in window.message.text()
    window.message.accept()
