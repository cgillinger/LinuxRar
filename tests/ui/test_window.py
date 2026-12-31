import gc
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QLineEdit

from day41.backends.base import Capability
from day41.core.disk import DiskEntry, list_folder
from day41.core.formats import RAR, Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.ui.entry_model import CHECKSUM, NAME, PACKED, SIZE, TYPE, escape_text, format_time
from day41.ui.main_window import MainWindow, gc_paused

ENTRIES = [
    ArchiveEntry("zeta.txt", size=5, encrypted=True),
    ArchiveEntry("../up.txt"),
    ArchiveEntry("/etc/x"),
    ArchiveEntry("Alpha.txt", size=2000),
    ArchiveEntry("sub/inner/needle.txt", size=1),
    ArchiveEntry("evil\u202etxt.exe", size=10),
]


class Fake:
    capabilities = Capability.LIST

    def abilities(self, format_name: str) -> Capability:
        return self.capabilities

    @property
    def creatable(self) -> tuple[Format, ...]:
        return (RAR,) if self.capabilities & Capability.CREATE else ()

    def __init__(self) -> None:
        self.release = threading.Event()
        self.passwords: list[str | None] = []

    def can_open(self, archive: Path) -> bool:
        return archive.suffix == ".rar"

    def list_archive(self, archive: Path, password: str | None = None) -> ArchiveListing:
        self.passwords.append(password)
        if archive.name.startswith("slow"):
            self.release.wait(10)
            if archive.name == "slow-locked.rar":
                raise ArchiveError(ErrorKind.PASSWORD_REQUIRED)
            return ArchiveListing(archive, "RAR", [ArchiveEntry("stale")])
        if archive.name == "locked.rar" and password != "right":
            raise ArchiveError(
                ErrorKind.WRONG_PASSWORD if password else ErrorKind.PASSWORD_REQUIRED
            )
        if archive.name == "noengine.rar":
            raise ArchiveError(ErrorKind.ENGINE_MISSING)
        if archive.name == "crash.rar":
            raise RuntimeError("secret")
        return ArchiveListing(archive, "RAR", ENTRIES, warnings=["<b>odd\x1b</b>"])


@pytest.fixture
def backend() -> Iterator[Fake]:
    fake = Fake()
    yield fake
    fake.release.set()


ARCHIVES = ("a.rar", "locked.rar", "noengine.rar", "crash.rar", "slow.rar", "slow-locked.rar")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name in (*ARCHIVES, "notes.txt", ".hidden"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "docs").mkdir()
    return tmp_path


@pytest.fixture
def opened() -> list[DiskEntry]:
    return []


@pytest.fixture
def window(qtbot, backend, folder, opened):  # type: ignore[no-untyped-def]
    win = MainWindow(backend, opener=opened.append)
    qtbot.addWidget(win)
    win.show()
    with qtbot.waitSignal(win.listing_finished, timeout=5000):
        win.open_path(folder)
    yield win
    backend.release.set()
    win.wait_for_jobs()


def wait(qtbot, window: MainWindow, action) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        action()


def load(qtbot, window: MainWindow, name: str) -> None:  # type: ignore[no-untyped-def]
    folder = window.cwd
    wait(qtbot, window, lambda: window.open_path(Path(folder, name)))


def shown(window: MainWindow) -> list[str]:
    model = window.model
    return [model.index(r, NAME).data() for r in range(model.rowCount())]


def enter(qtbot, window: MainWindow, name: str) -> None:  # type: ignore[no-untyped-def]
    window.view.setCurrentIndex(window.model.index(window.model.row_of(name), 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)


def type_address(window: MainWindow, text: str) -> None:
    window.address.setText(text)
    window.address.returnPressed.emit()


INSIDE = ["..", "..", "etc", "sub", "Alpha.txt", "evil\\u202etxt.exe", "zeta.txt*"]


def test_disk_mode(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    assert shown(window)[:2] == ["..", "docs"]
    assert ".hidden" not in shown(window)
    assert window.view.isColumnHidden(PACKED) and window.view.isColumnHidden(CHECKSUM)
    assert not window.find_action.isEnabled() and not window.info_action.isEnabled()
    window.hidden_action.trigger()
    assert ".hidden" in shown(window)
    window.view.sortByColumn(NAME, Qt.SortOrder.DescendingOrder)
    assert shown(window)[0] == ".."
    window.view.selectAll()
    assert window.status.text().startswith(f"{window.model.rowCount() - 1} selected")
    wait(qtbot, window, lambda: enter(qtbot, window, "docs"))
    assert window.address.text() == str(folder / "docs")
    wait(qtbot, window, window.back_action.trigger)
    assert window.address.text() == str(folder)
    wait(qtbot, window, window.forward_action.trigger)
    wait(qtbot, window, lambda: qtbot.keyClick(window.view, Qt.Key.Key_Backspace))
    assert window.view.currentIndex().data() == "docs"


def test_root_has_no_parent_row(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wait(qtbot, window, lambda: type_address(window, "/"))
    assert ".." not in shown(window)
    assert not window.up_action.isEnabled()


def test_enter_archive_and_leave_it(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    wait(qtbot, window, lambda: enter(qtbot, window, "a.rar"))
    assert shown(window) == INSIDE
    assert not window.view.isColumnHidden(PACKED)
    assert window.model.index(window.model.row_of("Alpha.txt"), TYPE).data()
    assert "could not be understood" in window.notice_label.text()
    assert window.details.toPlainText() == "<b>odd\\u001b</b>"
    assert window.notice_label.textFormat() == Qt.TextFormat.PlainText
    wait(qtbot, window, lambda: enter_parent(qtbot, window))
    assert not window.in_archive
    assert window.view.currentIndex().data() == "a.rar"


def enter_parent(qtbot, window: MainWindow) -> None:  # type: ignore[no-untyped-def]
    window.view.setCurrentIndex(window.model.index(0, 0))
    qtbot.keyClick(window.view, Qt.Key.Key_Return)


def test_files_open_externally_only_on_disk(qtbot, window, opened) -> None:  # type: ignore[no-untyped-def]
    wait(qtbot, window, lambda: enter(qtbot, window, "notes.txt"))
    assert [e.name for e in opened] == ["notes.txt"]
    load(qtbot, window, "a.rar")
    enter(qtbot, window, "Alpha.txt")
    window.wait_for_jobs()
    qtbot.wait(50)
    assert len(opened) == 1


def test_address_never_leaves_archive_for_hostile_names(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "a.rar")
    archive = str(folder / "a.rar")
    for inner in ("..", "etc", "sub/inner"):
        type_address(window, f"{archive}/{inner}")
        assert window.in_archive and window.address.text() == f"{archive}/{inner}"
    type_address(window, f"{archive}/../../etc")
    assert window.in_archive and "No such folder" in window.notice_label.text()
    wait(qtbot, window, lambda: type_address(window, str(folder / "docs")))
    assert not window.in_archive
    wait(qtbot, window, lambda: type_address(window, f"{archive}/sub"))
    assert shown(window) == ["..", "inner"]


def test_sorting_keeps_parent_first(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "a.rar")
    for order in (Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder):
        window.view.sortByColumn(SIZE, order)
        assert shown(window)[0] == ".."
    assert shown(window)[-1] == ".." or shown(window)[-1] != "Alpha.txt"


def test_mark_and_info(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "a.rar")
    window.view.clearSelection()
    window.view.setCurrentIndex(window.model.index(window.model.row_of("Alpha.txt"), 0))
    window.view.clearSelection()
    qtbot.keyClick(window.view, Qt.Key.Key_Space)
    qtbot.keyClick(window.view, Qt.Key.Key_Insert)
    assert window.status.text().startswith("2 selected")
    window.info_action.trigger()
    assert window.info_dialog is not None and window.info_dialog.isVisible()
    window.info_dialog.reject()


def test_menus_and_icon(window) -> None:  # type: ignore[no-untyped-def]
    titles = [a.text() for a in window.menuBar().actions()]
    letters = [t[t.index("&") + 1].upper() for t in titles]
    assert len(set(letters)) == len(letters)
    assert not set(letters) & set("AETVWMPLRXIQGB")
    assert not window.windowIcon().pixmap(64, 64).isNull()


def test_search_is_debounced_and_shows_paths(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "a.rar")
    window.search.setText("NEEDLE")
    assert shown(window) == INSIDE
    qtbot.waitUntil(lambda: shown(window) == ["sub/inner/needle.txt"], timeout=3000)
    window.search.clear()
    qtbot.waitUntil(lambda: shown(window) == INSIDE, timeout=3000)


@pytest.mark.parametrize("name", ["slow.rar", "slow-locked.rar"])
def test_stale_result_is_discarded(qtbot, window, backend, folder, name) -> None:  # type: ignore[no-untyped-def]
    window.open_path(folder / name)
    load(qtbot, window, "a.rar")
    backend.release.set()
    window.wait_for_jobs()
    qtbot.wait(50)
    assert shown(window) == INSIDE
    assert window.password_dialog is None


def test_hung_folder_does_not_block(qtbot, backend, folder) -> None:  # type: ignore[no-untyped-def]
    release = threading.Event()

    def lister(path: str) -> list[DiskEntry]:
        if path.endswith("docs"):
            release.wait(10)
        return list_folder(path)

    win = MainWindow(backend, lister=lister)
    qtbot.addWidget(win)
    win.open_path(folder / "docs")
    wait(qtbot, win, lambda: win.open_path(folder))
    release.set()
    win.wait_for_jobs()
    qtbot.wait(50)
    assert win.cwd == str(folder)


def test_unreadable_vanishing_and_non_utf8(qtbot, window, folder, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    wait(qtbot, window, lambda: window.open_path(folder / "gone"))
    assert window.notice.isVisible() and window.cwd == str(folder)

    def denied(path: str) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(window, "_lister", denied)
    wait(qtbot, window, lambda: window.open_path(folder / "docs"))
    assert "Permission denied" in window.notice_label.text()
    monkeypatch.undo()
    with open(os.fsencode(folder / "docs") + b"/bad\xff", "wb"):
        pass
    wait(qtbot, window, lambda: window.open_path(folder / "docs"))
    assert shown(window) == ["..", "bad\\udcff"]


def test_large_disk_folder_does_not_stall(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    big = folder / "docs"
    for i in range(20_000):
        os.close(os.open(big / f"file{i:05}.txt", os.O_CREAT | os.O_WRONLY))
    gaps, last = [0.0], [time.perf_counter()]

    def tick() -> None:
        now = time.perf_counter()
        gaps[0], last[0] = max(gaps[0], now - last[0]), now

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(5)
    last[0] = time.perf_counter()
    wait(qtbot, window, lambda: window.open_path(big))
    tick()
    timer.stop()
    assert window.model.rowCount() == 20_001
    # Generous: the machine that runs this may be heavily loaded.
    assert gaps[0] < 0.5, f"stall {gaps[0]:.3f} s"


def test_gc_pause_is_counted() -> None:
    assert gc.isenabled()
    first, second = gc_paused(), gc_paused()
    first.__enter__()
    second.__enter__()
    first.__exit__(None, None, None)
    assert not gc.isenabled()
    second.__exit__(None, None, None)
    assert gc.isenabled()


def test_password_flow(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "locked.rar")
    dialog = window.password_dialog
    assert dialog is not None
    assert dialog.edit.echoMode() == QLineEdit.EchoMode.Password
    dialog.show_button.click()
    assert dialog.edit.echoMode() == QLineEdit.EchoMode.Normal
    for attempt in ("wrong", "right"):
        assert window.password_dialog is not None
        window.password_dialog.edit.setText(attempt)
        with qtbot.waitSignal(window.listing_finished, timeout=5000):
            window.password_dialog.accept()
    assert backend.passwords == [None, "wrong", "right"]
    assert window.password_dialog is None
    assert shown(window) == INSIDE


def test_password_cancel(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "locked.rar")
    assert window.password_dialog is not None
    window.password_dialog.reject()
    assert window.password_dialog is None
    assert backend.passwords == [None]
    assert not window.in_archive


@pytest.mark.parametrize(
    ("name", "expected"), [("noengine.rar", "rar engine"), ("crash.rar", "unexpected")]
)
def test_errors_are_reported(qtbot, window, name, expected) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, name)
    assert expected in window.notice_label.text()
    assert "secret" not in window.notice_label.text() + window.details.toPlainText()


def test_drop_opens_archive(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(folder / "a.rar"))])
    event = QDropEvent(
        QPointF(1, 1),
        Qt.DropAction.CopyAction,
        data,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.dropEvent(event)
    assert shown(window) == INSIDE


def test_escaping_and_out_of_range_time() -> None:
    assert escape_text("a\n\udcff\u2066") == "a\\u000a\\udcff\\u2066"
    assert format_time(10**30) == "?"
    assert format_time(None) == ""
