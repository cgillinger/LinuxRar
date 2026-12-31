import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtWidgets import QApplication

from day41.backends.base import Capability
from day41.core.formats import RAR, Format
from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.operations import Report
from day41.ui import clipboard
from day41.ui.main_window import MainWindow


class Fake:
    capabilities = Capability.LIST | Capability.EXTRACT | Capability.UPDATE | Capability.CREATE

    def abilities(self, format_name: str) -> Capability:
        return self.capabilities

    @property
    def creatable(self) -> tuple[Format, ...]:
        return (RAR,) if self.capabilities & Capability.CREATE else ()

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix == ".rar"

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        return ArchiveListing(archive, "RAR", [ArchiveEntry("sub/x.txt", size=2)])

    def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        self.options = options
        (options.destination / "x.txt").write_text("hi")
        return Report(files_done=1)


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    disk = tmp_path / "disk"
    disk.mkdir()
    (disk / "a.rar").write_bytes(b"rar")
    win = MainWindow(Fake(), temp_root=tmp_path / "temp")
    win.disk = disk
    qtbot.addWidget(win)
    with qtbot.waitSignal(win.listing_finished, timeout=5000):
        win.open_path(disk)
    return win


def urls() -> list[Path]:
    data = QApplication.clipboard().mimeData()
    return [] if data is None else [Path(u.toLocalFile()) for u in data.urls()]


def test_copy_from_disk_and_full_names(window) -> None:  # type: ignore[no-untyped-def]
    window.view.selectAll()
    window.copy_files_action.trigger()
    assert urls() == [window.disk / "a.rar"]
    window.copy_names_action.trigger()
    assert QApplication.clipboard().text() == str(window.disk / "a.rar")


def test_copy_from_archive_extracts_first(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    QApplication.clipboard().clear()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(window.disk / "a.rar", inner="sub")
    window.view.selectAll()
    window.copy_files_action.trigger()
    qtbot.waitUntil(lambda: bool(urls()))
    assert [p.read_text() for p in urls()] == ["hi"]
    assert window._backend.options.base == "sub"
    assert window._backend.options.entries == ["sub/x.txt"]
    window.close()
    assert not any(p.exists() for p in urls())


def test_paste_to_disk_never_replaces(qtbot, window, tmp_path) -> None:  # type: ignore[no-untyped-def]
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.rar").write_bytes(b"new")
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(other / "a.rar"))])
    QApplication.clipboard().setMimeData(data)
    window.paste_action.trigger()
    qtbot.waitUntil(lambda: (window.disk / "a(1).rar").exists())
    assert (window.disk / "a.rar").read_bytes() == b"rar"
    assert (window.disk / "a(1).rar").read_bytes() == b"new"


def test_failed_paste_leaves_nothing_half_done(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    source, folder = tmp_path / "s", tmp_path / "d"
    source.mkdir()
    folder.mkdir()
    (source / "f").write_text("data")
    (folder / "s").write_text("mine")
    assert clipboard.paste_into(source, [source]) == [str(source)]

    def fail(*_: object, **__: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(clipboard.shutil, "copytree", fail)
    assert clipboard.paste_into(folder, [source]) == [str(source)]
    assert [p.name for p in folder.iterdir()] == ["s"]
    assert (folder / "s").read_text() == "mine" and (source / "f").read_text() == "data"


def test_the_program_can_end_with_files_on_the_clipboard(tmp_path) -> None:  # type: ignore[no-untyped-def]
    code = (
        "from pathlib import Path\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from day41.ui.clipboard import file_data, release\n"
        "app = QApplication([])\n"
        "QApplication.clipboard().setMimeData(file_data([Path('/x')]))\n"
        "release()\n"
    )
    assert subprocess.run([sys.executable, "-c", code], timeout=30).returncode == 0
