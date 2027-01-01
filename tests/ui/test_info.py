import os
import threading
from collections.abc import Iterator
from contextlib import AbstractContextManager
from pathlib import Path

import pytest

from day41.core import diskinfo
from day41.ui.info import DiskInfoDialog


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"a" * 10)
    (root / "sub" / "evil\u202etxt.e\u202exe").write_bytes(b"e" * 5000)
    return root


def finish(qtbot, dialog: DiskInfoDialog) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: not dialog.busy, timeout=5000)
    dialog.background.wait(5)


def test_numbers_and_escaped_names(qtbot, tree: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = DiskInfoDialog([str(tree)])
    qtbot.addWidget(dialog)
    finish(qtbot, dialog)
    assert (dialog.files.text(), dialog.folders.text(), dialog.links.text()) == ("2", "2", "0")
    assert "evil\\u202etxt" in dialog.largest.text()
    assert "\u202e" not in dialog.largest.text()
    names = [dialog.types.item(row, 0).text() for row in range(dialog.types.rowCount())]
    assert names == [".e\\u202exe", ".txt"]
    dialog.estimate_button.click()
    finish(qtbot, dialog)
    assert "MiB, zlib)" in dialog.estimate_label.text()
    assert dialog.estimate_button.isEnabled() and not dialog.stop_button.isEnabled()


@pytest.mark.parametrize("how", ["stop", "reject"])
def test_cancel_stops_the_walk(  # type: ignore[no-untyped-def]
    qtbot, monkeypatch, tree: Path, how: str
) -> None:
    entered, release = threading.Event(), threading.Event()
    real = os.scandir

    def slow(path: str) -> "AbstractContextManager[Iterator[os.DirEntry[str]]]":
        entered.set()
        release.wait(5)
        return real(path)

    monkeypatch.setattr(diskinfo.os, "scandir", slow)
    dialog = DiskInfoDialog([str(tree)])
    qtbot.addWidget(dialog)
    assert entered.wait(5)
    assert dialog.busy and not dialog.estimate_button.isEnabled()
    getattr(dialog, how)()
    release.set()
    finish(qtbot, dialog)
    assert dialog.totals.cancelled
    assert (dialog.totals.files, dialog.totals.folders) == (0, 1)
    assert "not complete" in dialog.status.text()


def test_info_in_disk_mode(qtbot, tree: Path) -> None:  # type: ignore[no-untyped-def]
    from day41.backends.rar.backend import RarBackend
    from day41.ui.main_window import MainWindow

    window = MainWindow(RarBackend())
    qtbot.addWidget(window)
    window.open_path(tree)
    window.wait_for_jobs()
    qtbot.waitUntil(lambda: window.cwd == str(tree), timeout=5000)
    window.view.clearSelection()
    window.info_action.trigger()  # the folder shown
    dialog = window.info_dialog
    assert isinstance(dialog, DiskInfoDialog)
    finish(qtbot, dialog)
    assert (dialog.files.text(), dialog.folders.text()) == ("2", "1")
    dialog.reject()
    window.view.selectAll()
    window.info_action.trigger()  # the selection
    dialog = window.info_dialog
    assert isinstance(dialog, DiskInfoDialog)
    finish(qtbot, dialog)
    assert (dialog.files.text(), dialog.folders.text()) == ("2", "1")
    dialog.reject()
