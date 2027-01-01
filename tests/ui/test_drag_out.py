from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QApplication

from day41.backends.base import Capability
from day41.core.formats import RAR, Format
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import Report
from day41.ui.clipboard import DRAG_LIMIT
from day41.ui.main_window import MainWindow


class Fake:
    capabilities = Capability.LIST | Capability.EXTRACT

    def __init__(self) -> None:
        self.sizes = [3, 3]
        self.damaged = False
        self.error: ErrorKind | None = None
        self.worst: ErrorKind | None = None
        self.runs = 0

    def abilities(self, format_name: str) -> Capability:
        return self.capabilities

    @property
    def creatable(self) -> tuple[Format, ...]:
        return (RAR,)

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix == ".rar"

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        entries = [ArchiveEntry(n, size=s) for n, s in zip(("one", "two"), self.sizes, strict=True)]
        return ArchiveListing(archive, "RAR", entries, damaged=self.damaged)

    def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        self.runs += 1
        if self.error is not None:
            raise ArchiveError(self.error)
        for name in options.entries:
            (options.destination / name).write_text(name)
        return Report(files_done=len(options.entries), worst=self.worst)


@pytest.fixture
def dragged(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[Path], object, object]]:
    seen: list[tuple[list[Path], object, object]] = []

    def record(drag: QDrag, action: Qt.DropAction) -> Qt.DropAction:
        paths = [Path(u.toLocalFile()) for u in drag.mimeData().urls()]
        seen.append((paths, drag.source(), action))
        return action

    monkeypatch.setattr(QDrag, "exec", record)
    # Offscreen nobody holds the mouse; the drag only goes on while the button is held.
    monkeypatch.setattr(
        QApplication, "mouseButtons", staticmethod(lambda: Qt.MouseButton.LeftButton)
    )
    return seen


def opened(qtbot, tmp_path: Path, backend: Fake) -> MainWindow:  # type: ignore[no-untyped-def]
    (tmp_path / "a.rar").write_bytes(b"rar")
    window = MainWindow(backend, temp_root=tmp_path / "temp")
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(tmp_path / "a.rar")
    window.view.selectAll()
    return window


def test_drag_extracts_into_a_private_folder(qtbot, tmp_path, dragged) -> None:  # type: ignore[no-untyped-def]
    window = opened(qtbot, tmp_path, Fake())
    window.view.drag_requested.emit()
    paths, source, action = dragged[0]
    assert {p.name: p.read_text() for p in paths} == {"one": "one", "two": "two"}
    assert all(p.is_relative_to(tmp_path / "temp") for p in paths)
    assert source is window.view and action == Qt.DropAction.CopyAction
    assert QApplication.overrideCursor() is None
    window.view.drag_requested.emit()
    assert dragged[1][0][0].parent != paths[0].parent


@pytest.mark.parametrize(
    ("sizes", "damaged", "text"),
    [
        ([DRAG_LIMIT, 1], False, "Too much to drag"),
        ([3, 3], True, "press Ctrl+C"),
    ],
)
def test_nothing_is_extracted_for_a_refused_drag(  # type: ignore[no-untyped-def]
    qtbot, tmp_path, dragged, sizes, damaged, text
) -> None:
    backend = Fake()
    backend.sizes, backend.damaged = sizes, damaged
    window = opened(qtbot, tmp_path, backend)
    window.view.drag_requested.emit()
    assert not dragged and not backend.runs
    assert text in window.status.text()


@pytest.mark.parametrize("failure", ["error", "worst"])
def test_failed_extraction_says_so_and_does_not_drag(qtbot, tmp_path, dragged, failure) -> None:  # type: ignore[no-untyped-def]
    backend = Fake()
    setattr(backend, failure, ErrorKind.READ)
    window = opened(qtbot, tmp_path, backend)
    window.view.drag_requested.emit()
    assert backend.runs == 1 and not dragged
    assert window.message is not None and "could not be read" in window.message.text()
    assert QApplication.overrideCursor() is None


def test_released_button_during_extraction_skips_the_drag(
    qtbot, tmp_path, dragged, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(QApplication, "mouseButtons", staticmethod(lambda: Qt.MouseButton.NoButton))
    window = opened(qtbot, tmp_path, Fake())
    window._drag_out()
    assert dragged == []
    assert "drag again" in window.status.text()
