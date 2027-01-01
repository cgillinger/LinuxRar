"""Ask before overwrite, comment from disk and ask-to-delete, through the window."""

from pathlib import Path

import pytest
from PySide6.QtCore import QFile, Qt

from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import locate
from day41.core.models import ArchiveError
from day41.core.operations import UpdateMode
from day41.license.service import RarLicense
from day41.ui.main_window import MainWindow

pytestmark = pytest.mark.engine
OLD = ["src/a.txt", "src/sub/g.txt", "src/sub/h.txt"]


@pytest.fixture(autouse=True)
def engine():  # type: ignore[no-untyped-def]
    try:
        found = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not found.can_write:
        pytest.skip("only unrar found; these tests need rar")
    return found


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    for name in OLD:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("old")
    win = MainWindow(RarBackend(), license_service=RarLicense(), temp_root=tmp_path / "temp")
    qtbot.addWidget(win)
    win.show()
    show(qtbot, win, tmp_path)
    yield win
    win.wait_for_jobs(5)
    win.temp.close()


def show(qtbot, window, folder: Path) -> None:  # type: ignore[no-untyped-def]
    window.open_path(folder)
    qtbot.waitUntil(lambda: window.cwd == str(folder) and not window.in_archive, timeout=20000)


def select(window, name: str) -> None:  # type: ignore[no-untyped-def]
    window.view.selectRow(window.model.row_of(name))


def press(window, text: str) -> None:  # type: ignore[no-untyped-def]
    next(b for b in window.message.buttons() if b.text().replace("&", "") == text).click()


def idle(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: not window.jobs.busy, timeout=20000)
    window.wait_for_jobs()
    qtbot.wait(100)


def add(qtbot, window, mode: UpdateMode) -> None:  # type: ignore[no-untyped-def]
    select(window, "src")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None, timeout=20000)
    dialog = window.add_dialog
    dialog.mode.setCurrentIndex(dialog.mode.findData(mode.value))
    dialog.accept()


def contents(tmp_path: Path) -> dict[str, str]:
    out = tmp_path / "out"
    backend = RarBackend()
    from day41.core.operations import ExtractOptions, JobControl, Overwrite

    job = ExtractOptions(tmp_path / "src.rar", out, overwrite=Overwrite.REPLACE)
    backend.extract(job, lambda _: None, JobControl(), lambda _: None)
    return {str(p.relative_to(out)): p.read_text() for p in out.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    ("button", "ticked", "replaced"),
    [
        ("Replace all", [], OLD),
        ("Skip all", [], []),
        ("Choose…", ["src/sub/g.txt"], ["src/sub/g.txt"]),
    ],
)
def test_ask_before_overwrite(qtbot, window, tmp_path, button, ticked, replaced) -> None:  # type: ignore[no-untyped-def]
    add(qtbot, window, UpdateMode.ASK)  # no archive yet: nothing to ask
    qtbot.waitUntil(lambda: (tmp_path / "src.rar").exists(), timeout=20000)
    idle(qtbot, window)
    for name in OLD:
        (tmp_path / name).write_text("new and longer")
    (tmp_path / "src/added.txt").write_text("added")
    window.message = None
    add(qtbot, window, UpdateMode.ASK)
    qtbot.waitUntil(lambda: window.message is not None, timeout=20000)
    assert "already in" in window.message.text()  # the only question
    assert all(name in window.message.text() for name in OLD)
    assert "added" not in window.message.text()
    press(window, button)
    if ticked:
        files = window.flows.choose_dialog.files
        for row in range(files.count()):
            if files.item(row).text() in ticked:
                files.item(row).setCheckState(Qt.CheckState.Checked)
        window.flows.choose_dialog.accept()
    idle(qtbot, window)
    expected = {name: "new and longer" if name in replaced else "old" for name in OLD}
    assert contents(tmp_path) == expected | {"src/added.txt": "added"}


def test_comment_without_opening(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    add(qtbot, window, UpdateMode.ADD_REPLACE)
    qtbot.waitUntil(lambda: (tmp_path / "src.rar").exists(), timeout=20000)
    idle(qtbot, window)
    select(window, "src.rar")
    window.comment_action.trigger()
    qtbot.waitUntil(lambda: window.editing.comment_dialog is not None, timeout=20000)
    window.editing.comment_dialog.editor.edit.setPlainText("from disk")
    window.editing.comment_dialog.accept()
    idle(qtbot, window)
    assert not window.in_archive
    assert RarBackend().list_archive(tmp_path / "src.rar").comment.strip() == "from disk"


def test_ask_to_delete_after_extracting(qtbot, window, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    add(qtbot, window, UpdateMode.ADD_REPLACE)
    qtbot.waitUntil(lambda: (tmp_path / "src.rar").exists(), timeout=20000)
    idle(qtbot, window)
    moved: list[str] = []
    monkeypatch.setattr(QFile, "moveToTrash", lambda path: moved.append(path) or True)
    window.message = None
    select(window, "src.rar")
    window.extract_action.trigger()
    qtbot.waitUntil(lambda: window.extract_dialog is not None, timeout=20000)
    window.extract_dialog.delete.button(3).setChecked(True)
    window.extract_dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=20000)
    assert "Delete src.rar now?" in window.message.text()
    press(window, "Delete")
    qtbot.waitUntil(lambda: moved == [str(tmp_path / "src.rar")], timeout=20000)
    idle(qtbot, window)


def test_excluded_files_are_not_asked_about(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    add(qtbot, window, UpdateMode.ADD_REPLACE)
    qtbot.waitUntil(lambda: (tmp_path / "src.rar").exists(), timeout=20000)
    idle(qtbot, window)
    for name in OLD:
        (tmp_path / name).write_text("new and longer")
    window.message = None
    select(window, "src")
    window.add_action.trigger()
    qtbot.waitUntil(lambda: window.add_dialog is not None, timeout=20000)
    dialog = window.add_dialog
    dialog.mode.setCurrentIndex(dialog.mode.findData(UpdateMode.ASK.value))
    dialog.exclude.setText("g.*")
    dialog.accept()
    qtbot.waitUntil(lambda: window.message is not None, timeout=20000)
    assert "src/a.txt" in window.message.text() and "g.txt" not in window.message.text()
    press(window, "Replace all")
    idle(qtbot, window)
    expected = {name: "new and longer" for name in OLD} | {"src/sub/g.txt": "old"}
    assert contents(tmp_path) == expected
