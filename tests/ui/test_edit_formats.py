"""Delete in the window on a real 7z and a real TAR.GZ."""

import shutil
import tarfile
from pathlib import Path

import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QMessageBox

from day41.backends.base import Capability
from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core.operations import CreateOptions, JobControl
from day41.ui.main_window import MainWindow


class NoRar:
    capabilities = Capability.NONE
    creatable = ()

    def can_open(self, archive: Path) -> bool:
        return False

    def outdated_engine(self) -> None:
        return None


@pytest.mark.parametrize("suffix", ["7z", "tar.gz"])
def test_delete_in_the_window(qtbot, tmp_path: Path, suffix: str) -> None:  # type: ignore[no-untyped-def]
    if suffix == "7z" and not (shutil.which("7z") or shutil.which("7zz")):
        pytest.skip("no 7z")
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text(name)
    archive = tmp_path / f"x.{suffix}"
    backend = Backends(NoRar(), LibarchiveBackend(), SevenZipBackend())
    options = CreateOptions(archive=archive, sources=[tmp_path / "a.txt", tmp_path / "b.txt"])
    backend.create(options, lambda _: None, JobControl())
    window = MainWindow(backend, temp_root=tmp_path / "temp")
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(archive)

    index = next(
        window.model.index(row, 0)
        for row in range(window.model.rowCount())
        if (node := window.model.node(row)) is not None and node.name == "a.txt"
    )
    flags = QItemSelectionModel.SelectionFlag
    window.view.selectionModel().select(index, flags.ClearAndSelect | flags.Rows)
    assert window.delete_action.isEnabled() and window.rename_action.isEnabled()
    assert window.add_action.isEnabled()
    assert not window.comment_action.isVisible()
    window.delete_action.trigger()
    next(
        b
        for b in window.message.buttons()
        if window.message.buttonRole(b) == QMessageBox.ButtonRole.YesRole
    ).click()

    def gone() -> None:
        assert window.listing is not None
        assert [entry.path for entry in window.listing.entries] == ["b.txt"]

    qtbot.waitUntil(gone, timeout=10_000)
    if suffix == "tar.gz":
        with tarfile.open(archive) as tar:
            assert tar.getnames() == ["b.txt"]
