"""Tools → Convert archives in the window, with a fake backend."""

from pathlib import Path

import pytest
from test_commands import SECRET, Fake, License, done, load, select

from day41.core.formats import RAR, ZIP, Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import Report
from day41.license.api import LicenseState
from day41.ui import editing
from day41.ui.convert import ConvertDialog, SummaryDialog
from day41.ui.main_window import MainWindow, PasswordDialog


class Converting(Fake):
    creatable: tuple[Format, ...] = (RAR, ZIP)

    def list_archive(self, archive, password=None, *, name_encoding=""):  # type: ignore[no-untyped-def]
        entry = ArchiveEntry("a.txt", size=1, encrypted=self.encrypted)
        return ArchiveListing(archive, "RAR", [entry])

    def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        report = super().extract(options, progress, control, on_conflict)
        options.destination.mkdir()
        (options.destination / "a.txt").write_text("a")
        return report

    def create(self, options, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("create", options))
        self._work(progress, control)
        options.archive.write_bytes(b"new archive")
        return Report()


@pytest.fixture
def backend():  # type: ignore[no-untyped-def]
    fake = Converting()
    yield fake
    fake.go.set()


@pytest.fixture
def window(qtbot, backend, tmp_path):  # type: ignore[no-untyped-def]
    for name in ("a.rar", "b.rar"):
        (tmp_path / name).write_bytes(b"x")
    made = MainWindow(backend, license_service=License(LicenseState(False, day=1)))
    qtbot.addWidget(made)
    made.show()
    load(qtbot, made, tmp_path)
    yield made
    backend.go.set()
    made.jobs.cancel()
    made.wait_for_jobs(5)


@pytest.fixture(autouse=True)
def trashed(monkeypatch) -> list[str]:  # type: ignore[no-untyped-def]
    """Never the real trash."""
    moved: list[str] = []

    def move(path: str) -> bool:
        moved.append(path)
        Path(path).unlink()
        return True

    monkeypatch.setattr(editing.QFile, "moveToTrash", move)
    return moved


def ask(window: MainWindow) -> ConvertDialog:
    window.convert_action.trigger()
    return window.findChildren(ConvertDialog)[-1]


def files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.is_file() or p.name.startswith(".day41"))


def summary(qtbot, window: MainWindow) -> str:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: bool(window.findChildren(SummaryDialog)), timeout=5000)
    return window.findChildren(SummaryDialog)[-1].text.toPlainText()


def test_dialog_options_and_summary(qtbot, window, backend, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert window.convert_action.shortcut().toString() == "Alt+Q"
    select(window, "a.rar", "b.rar")
    dialog = ask(window)
    assert not dialog.delete.isChecked() and dialog.folder.path() == ""
    assert dialog.solid.isEnabled() and dialog.recovery.isEnabled()
    dialog.solid.setChecked(True)
    dialog.format.setCurrentIndex(1)
    assert not dialog.solid.isEnabled() and not dialog.recovery.isEnabled()
    dialog.level.setCurrentIndex(5)
    dialog.accept()
    text = summary(qtbot, window)
    done(qtbot, window)
    made = [o for name, o in backend.calls if name == "create"]
    assert [(o.level, o.solid, o.recovery_percent) for o in made] == [(5, False, None)] * 2
    assert "a.rar: converted to" in text and "b.rar: converted to" in text
    assert files(tmp_path) == ["a.rar", "a.zip", "b.rar", "b.zip"]


def test_trashing_the_open_archive_leaves_it(qtbot, window, tmp_path, trashed) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, tmp_path / "a.rar")
    dialog = ask(window)
    dialog.delete.setChecked(True)
    dialog.accept()
    assert "moved to the trash" in summary(qtbot, window)
    assert trashed == [str(tmp_path / "a.rar")]
    qtbot.waitUntil(lambda: not window.in_archive and window.cwd == str(tmp_path), timeout=5000)
    assert files(tmp_path) == ["a(1).rar", "b.rar"]


def test_password_is_asked_once(qtbot, window, backend, tmp_path, trashed) -> None:  # type: ignore[no-untyped-def]
    backend.encrypted = True
    select(window, "a.rar")
    dialog = ask(window)
    dialog.delete.setChecked(True)
    dialog.accept()
    qtbot.waitUntil(lambda: window.password_dialog is not None, timeout=5000)
    prompt = window.password_dialog
    assert isinstance(prompt, PasswordDialog)
    prompt.edit.setText(SECRET)
    prompt.accept()
    text = summary(qtbot, window)
    assert "not encrypted" in text and SECRET not in text
    assert "original was kept, because not everything" in text
    assert trashed == [] and (tmp_path / "a.rar").exists()
    assert window.password_dialog is None
    assert len(window.findChildren(PasswordDialog)) <= 1
    assert [p for name, p in backend.calls if name == "extract"] == [SECRET]
    assert [o.password for name, o in backend.calls if name == "create"] == [None]


def test_a_failure_is_in_the_summary(qtbot, window, backend, tmp_path) -> None:  # type: ignore[no-untyped-def]
    def broken(*_: object) -> Report:
        raise ArchiveError(ErrorKind.WRITE, "disk full")

    backend.create = broken
    select(window, "a.rar")
    dialog = ask(window)
    dialog.delete.setChecked(True)
    dialog.accept()
    text = summary(qtbot, window)
    assert "a.rar: " in text and "disk full" in text
    assert files(tmp_path) == ["a.rar", "b.rar"]


def test_cancel_leaves_nothing(qtbot, window, backend, tmp_path) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    select(window, "a.rar")
    ask(window).accept()
    qtbot.waitUntil(lambda: any(n == "extract" for n, _ in backend.calls), timeout=5000)
    window.jobs.cancel()
    done(qtbot, window)
    assert files(tmp_path) == ["a.rar", "b.rar"]
    assert not window.findChildren(SummaryDialog)
