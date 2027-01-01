"""Getting the engine. Small stand-ins take the place of RARLAB's package."""

import gzip
import hashlib
import io
import os
import tarfile
import threading
import zipfile
import zlib
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from test_commands import Fake

from day41.backends.base import Capability
from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar import engine, install
from day41.backends.rar.backend import RarBackend
from day41.backends.rar.install import DoesNotRun, InstallError, RarInstaller
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core.models import ArchiveError, ErrorKind
from day41.ui import engine_setup
from day41.ui.main_window import MainWindow
from day41.ui.shell import Action, ShellJob

PROGRAM = b"#!/bin/sh\necho 7.30\n"


@pytest.fixture(autouse=True)
def no_engine(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("DAY41_RAR", raising=False)
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(engine, "_FALLBACK_DIRS", ())
    monkeypatch.setattr("platform.machine", lambda: "x86_64")


def package(path: Path, program: bytes = PROGRAM, **extra: bytes) -> bytes:
    files = {"rar": program, "unrar": program, "license.txt": b"THE TERMS", **extra}
    with tarfile.open(path, "w:gz") as made:
        for name, data in files.items():
            info = tarfile.TarInfo(f"rar/{name}")
            info.size, info.mode = len(data), 0o755
            made.addfile(info, io.BytesIO(data))
    return path.read_bytes()


class Backend(Fake):
    @property
    def capabilities(self):  # type: ignore[no-untyped-def,override]
        reading = Capability.LIST | Capability.TEST | Capability.EXTRACT
        return reading if RarInstaller().missing() else Fake.capabilities


@pytest.fixture
def saved(tmp_path, monkeypatch) -> Path:  # type: ignore[no-untyped-def]
    """The desktop's download folder."""
    folder = tmp_path / "Hämtningar"
    folder.mkdir()
    monkeypatch.setattr(engine_setup, "downloads", lambda: folder)
    monkeypatch.setattr(engine_setup, "LOOK_MS", 20)
    return folder


def start(qtbot, action, path):  # type: ignore[no-untyped-def]
    window = MainWindow(Backend(), installer=RarInstaller())
    qtbot.addWidget(window)
    window.show()
    ShellJob(window, action, [path]).start()
    qtbot.waitUntil(lambda: window.engine_dialog is not None, timeout=5000)
    return window


def shown(qtbot, dialog) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: dialog.license.toPlainText() == "THE TERMS", timeout=5000)


def test_download_is_found_and_installed(qtbot, tmp_path, saved, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    pages = []
    monkeypatch.setattr(
        engine_setup.QDesktopServices, "openUrl", lambda url: pages.append(url.toString()) or True
    )
    window = start(qtbot, None, tmp_path)
    dialog = window.engine_dialog
    dialog.page.click()
    assert pages == ["https://www.rarlab.com/download.htm"]
    whole = package(tmp_path / "p.tgz")
    target = saved / "rarlinux-x64-731(1).tar.gz"
    target.write_bytes(whole[: len(whole) // 2])  # still being downloaded
    qtbot.wait(150)
    assert dialog.license.isHidden() and dialog.install.isHidden()
    assert dialog.error.isHidden()
    target.write_bytes(whole)
    shown(qtbot, dialog)
    installer = RarInstaller()
    assert not installer.folder.exists() and installer.missing()
    assert not dialog.install.isDefault() and dialog.no.isDefault()
    assert "does not know" in dialog.text.text()
    dialog.install.click()
    qtbot.waitUntil(lambda: window.engine_dialog is None, timeout=5000)
    assert engine.locate().path == installer.folder / "rar"
    assert engine.locate_unrar(engine.locate()).path == installer.folder / "unrar"
    assert window.notice.isHidden() and target.exists()
    window.wait_for_jobs()


def test_known_package_has_no_warning(qtbot, tmp_path, saved, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    data = package(saved / "rarlinux-x64-730.tar.gz")
    monkeypatch.setattr(install, "KNOWN", {hashlib.sha256(data).hexdigest()})
    window = start(qtbot, None, tmp_path)
    shown(qtbot, window.engine_dialog)
    assert "does not know" not in window.engine_dialog.text.text()
    window.engine_dialog.reject()
    window.wait_for_jobs()


def test_file_manager_job_goes_on_after_installing(qtbot, tmp_path, saved) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "n.txt").touch()
    package(saved / "rarlinux-x64-730.tar.gz")
    window = start(qtbot, Action.ADD_TO_NAME, tmp_path / "n.txt")
    shown(qtbot, window.engine_dialog)
    window.engine_dialog.install.click()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
    assert [kind for kind, _ in window._backend.calls] == ["create"]


def test_file_saved_elsewhere(qtbot, tmp_path, saved) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, None, tmp_path)
    window.engine_dialog.no.click()
    assert window.notice.isVisible() and window.engine_button.isVisible()
    window.engine_button.click()
    dialog = window.engine_dialog
    (tmp_path / "wrong.tar.gz").write_bytes(b"something else")
    dialog.use(tmp_path / "wrong.tar.gz")
    qtbot.waitUntil(lambda: "not a complete" in dialog.error.text(), timeout=5000)
    package(tmp_path / "any name")
    dialog.use(tmp_path / "any name")
    shown(qtbot, dialog)
    assert dialog.error.isHidden()
    dialog.no.click()  # the license is not accepted
    assert not RarInstaller().folder.exists()
    window.wait_for_jobs()


def test_program_that_does_not_run_is_not_installed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    installer = RarInstaller()
    package(tmp_path / "p.tgz", b"#!/bin/sh\nexit 1\n")
    with pytest.raises(InstallError):
        installer.install(installer.read(tmp_path / "p.tgz"))
    assert not installer.folder.exists() and not list(installer.folder.parent.iterdir())


def test_links_and_bombs_are_refused(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "p.tgz"
    package(path)
    RarInstaller().read(path)
    monkeypatch.setattr(install, "_CONTENT_LIMIT", 1000)
    package(path, big=bytes(2000))
    with pytest.raises(InstallError):
        RarInstaller().read(path)
    with tarfile.open(path, "w:gz") as made:
        link = tarfile.TarInfo("rar/rar")
        link.type, link.linkname = tarfile.SYMTYPE, "/bin/sh"
        made.addfile(link)
    with pytest.raises(InstallError):
        RarInstaller().read(path)


def test_not_offered_when_it_cannot_help(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    assert RarInstaller().supported()
    monkeypatch.setenv("DAY41_RAR", "/somewhere/rar")
    assert not RarInstaller().supported()
    monkeypatch.delenv("DAY41_RAR")
    monkeypatch.setattr("platform.machine", lambda: "aarch64")
    assert not RarInstaller().supported()


def test_no_web_browser(qtbot, tmp_path, saved, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(engine_setup.QDesktopServices, "openUrl", lambda url: False)
    window = start(qtbot, None, tmp_path)
    dialog = window.engine_dialog
    dialog.page.click()
    assert "rarlab.com/download.htm" in dialog.error.text()
    package(saved / "rarlinux-x64-730.tar.gz")
    shown(qtbot, dialog)  # still looking
    assert dialog.error.isHidden()
    dialog.reject()
    window.wait_for_jobs()


def broken_midway(whole: bytes) -> bytes:
    """Readable at first, then no longer a compressed stream."""
    stream = zlib.compressobj(wbits=31)
    start = stream.compress(gzip.decompress(whole)[:600]) + stream.flush(zlib.Z_FULL_FLUSH)
    return start + b"\x07" * 8


def test_unfinished_and_damaged_downloads_are_passed_over(tmp_path) -> None:  # type: ignore[no-untyped-def]
    installer = RarInstaller()
    whole = package(tmp_path / "rarlinux-x64-730.tar.gz")
    damaged = (
        whole[: len(whole) // 2],  # cancelled halfway
        whole[:20] + bytes(len(whole)),  # room reserved, not yet filled
        whole[:10] + b"\xff" * 40,  # not a compressed stream
        b"",
        broken_midway(whole),
    )
    for number, data in enumerate(damaged):
        newer = tmp_path / f"rarlinux-x64-731 ({number}).tar.gz"
        newer.write_bytes(data)
        os.utime(newer, (2_000_000_000 + number, 2_000_000_000 + number))
        with pytest.raises(InstallError):
            installer.read(newer)
    found = installer.find(tmp_path)
    assert found is not None and found.path.name == "rarlinux-x64-730.tar.gz"


def test_wrong_files_get_a_plain_sentence(qtbot, tmp_path, saved, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, None, tmp_path)
    dialog = window.engine_dialog
    (tmp_path / "random.tar.gz").write_bytes(os.urandom(100))
    with zipfile.ZipFile(tmp_path / "renamed.tar.gz", "w") as made:
        made.writestr("rar/rar", "x")
    (tmp_path / "empty.tar.gz").touch()
    (tmp_path / "folder.tar.gz").mkdir()
    monkeypatch.setattr(install, "_PACKAGE_LIMIT", 10_000)
    (tmp_path / "large.tar.gz").write_bytes(bytes(10_001))
    plain = "This file is not a complete RAR for Linux package."
    for name in ("random", "renamed", "empty", "folder", "large", "gone"):
        dialog.error.hide()
        dialog.use(tmp_path / f"{name}.tar.gz")
        qtbot.waitUntil(lambda: not dialog.error.isHidden(), timeout=5000)
        assert dialog.error.text() == plain, name
        assert dialog.choose.isEnabled() and dialog.install.isHidden()
    package(tmp_path / "right")
    dialog.use(tmp_path / "right")
    shown(qtbot, dialog)
    dialog.reject()
    window.wait_for_jobs()


def test_package_for_another_computer(qtbot, tmp_path, saved) -> None:  # type: ignore[no-untyped-def]
    other = saved / "rarlinux-arm-730.tar.gz"
    package(other, b"\x7fELF of another machine")
    window = start(qtbot, None, tmp_path)
    dialog = window.engine_dialog
    shown(qtbot, dialog)
    dialog.install.click()
    qtbot.waitUntil(lambda: "does not run on this computer" in dialog.error.text(), timeout=5000)
    assert "\n" not in dialog.error.text()  # no technical detail
    assert dialog.install.isHidden() and dialog.page.isVisible()
    qtbot.wait(150)  # the same file is not offered again
    assert dialog.install.isHidden() and not dialog.error.isHidden()
    package(saved / "rarlinux-x64-730.tar.gz")
    qtbot.waitUntil(dialog.install.isVisible, timeout=5000)
    dialog.install.click()
    qtbot.waitUntil(lambda: window.engine_dialog is None, timeout=5000)
    assert not RarInstaller().missing()
    window.wait_for_jobs()


def test_a_working_rar_is_kept_when_the_new_one_does_not_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    installer = RarInstaller()
    package(tmp_path / "good")
    installer.install(installer.read(tmp_path / "good"))
    package(tmp_path / "bad", b"not a program")
    with pytest.raises(DoesNotRun):
        installer.install(installer.read(tmp_path / "bad"))
    assert (installer.folder / "rar").read_bytes() == PROGRAM
    assert [p.name for p in installer.folder.parent.iterdir()] == ["rar"]


@pytest.mark.parametrize("way", ["accept", "reject", "close", "escape"])
def test_looking_stops_when_the_dialog_closes(qtbot, tmp_path, saved, way) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, None, tmp_path)
    dialog = window.engine_dialog
    assert dialog._timer.isActive()
    if way == "escape":
        qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    else:
        getattr(dialog, way)()
    assert window.engine_dialog is None and not dialog._timer.isActive()
    window.wait_for_jobs()


def test_dialog_waits_for_the_installation(qtbot, tmp_path, saved, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    package(saved / "rarlinux-x64-730.tar.gz")
    go = threading.Event()
    plain = RarInstaller.install

    def slow(self, package):  # type: ignore[no-untyped-def]
        go.wait(5)
        plain(self, package)

    monkeypatch.setattr(RarInstaller, "install", slow)
    window = start(qtbot, None, tmp_path)
    dialog = window.engine_dialog
    shown(qtbot, dialog)
    dialog.install.click()
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    dialog.close()
    assert dialog.isVisible() and window.engine_dialog is dialog
    go.set()
    qtbot.waitUntil(lambda: window.engine_dialog is None, timeout=5000)
    window.wait_for_jobs()


@pytest.mark.parametrize("location", ["", "/somewhere/Downloads"])
def test_download_folder(monkeypatch, location) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        engine_setup.QStandardPaths, "writableLocation", staticmethod(lambda _: location)
    )
    assert engine_setup.downloads() == (Path(location) if location else Path.home())


def test_not_now_leaves_a_way_back(qtbot, tmp_path, saved) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, None, tmp_path)
    window.engine_dialog.no.click()
    assert not window.protect_action.isEnabled()
    assert "Help menu" in window.notice_label.text() and window.engine_button.isVisible()
    assert "/usr/local/bin" not in window.notice_label.text()
    window.notice.hide()  # "Dismiss"
    help_menu = window.menuBar().actions()[-1].menu()
    assert window.engine_action in help_menu.actions() and window.engine_action.isVisible()
    window.engine_action.trigger()
    package(saved / "rarlinux-x64-730.tar.gz")
    shown(qtbot, window.engine_dialog)
    window.engine_dialog.install.click()
    qtbot.waitUntil(lambda: window.engine_dialog is None, timeout=5000)
    assert not window.engine_action.isVisible()
    window.wait_for_jobs()


def test_real_backends_without_rar(qtbot, tmp_path, saved, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("7z", "7zz", "bsdtar"):
        if Path("/usr/bin", name).exists():
            (tools / name).symlink_to(Path("/usr/bin", name))
    if not list(tools.iterdir()):
        pytest.skip("neither 7zip nor libarchive")
    monkeypatch.setenv("PATH", str(tools))
    (tmp_path / "a.rar").write_bytes(b"Rar!\x1a\x07\x01\x00")
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as made:
        made.writestr("inside.txt", "x")
    backends = Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())
    window = MainWindow(backends, installer=RarInstaller())
    qtbot.addWidget(window)
    window.show()
    ShellJob(window, None, [tmp_path / "a.rar"]).start()
    qtbot.waitUntil(lambda: window.engine_dialog is not None, timeout=5000)
    window.engine_dialog.no.click()
    qtbot.waitUntil(lambda: window.cwd == str(tmp_path), timeout=5000)
    assert "Help menu" in window.notice_label.text() and window.engine_button.isVisible()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(tmp_path / "b.zip")
    assert window.archive == str(tmp_path / "b.zip") and window.notice.isHidden()
    window.wait_for_jobs()


def test_not_now_from_add_to_archive(qtbot, tmp_path, saved) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "n.txt").touch()
    window = start(qtbot, Action.ADD_TO_NAME, tmp_path / "n.txt")
    window.engine_dialog.no.click()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert "Help menu" in window.message.text()
    window.message.accept()
    window.wait_for_jobs()


def test_rar_installed_beside_unrar_is_used_at_once(qtbot, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    unrar = tmp_path / "bin" / "unrar"
    unrar.parent.mkdir()
    unrar.write_bytes(PROGRAM)
    unrar.chmod(0o755)
    monkeypatch.setenv("PATH", str(unrar.parent))
    backend = RarBackend()
    assert not backend.creatable
    package(tmp_path / "p")
    RarInstaller().install(RarInstaller().read(tmp_path / "p"))
    assert not backend.creatable  # still the one found first
    backend.forget_engine()
    assert backend.creatable


class NoRarNoListing(Backend):
    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        if RarInstaller().missing():
            raise ArchiveError(ErrorKind.ENGINE_MISSING, "no rar")
        return super().list_archive(archive, password)


@pytest.mark.parametrize("answer", ["install", "not now"])
def test_double_clicked_archive_without_rar(qtbot, tmp_path, saved, answer) -> None:  # type: ignore[no-untyped-def]
    archive = tmp_path / "a.rar"
    archive.write_bytes(b"x")
    window = MainWindow(NoRarNoListing(), installer=RarInstaller())
    qtbot.addWidget(window)
    window.show()
    ShellJob(window, None, [archive]).start()
    qtbot.waitUntil(lambda: window.engine_dialog is not None, timeout=5000)
    qtbot.waitUntil(lambda: window.cwd == str(tmp_path), timeout=5000)
    if answer == "install":
        package(saved / "rarlinux-x64-730.tar.gz")
        shown(qtbot, window.engine_dialog)
        window.engine_dialog.install.click()
        qtbot.waitUntil(lambda: window.archive == str(archive), timeout=5000)
        assert window.notice.isHidden()
    else:
        window.engine_dialog.no.click()
        assert window.notice.isVisible() and window.engine_button.isVisible()
        assert "Help menu" in window.notice_label.text()
        selected = window.view.selectionModel().selectedRows()
        assert [i.data() for i in selected] == ["a.rar"]
        # Opening it again says the same, with the button.
        window.notice.hide()
        with qtbot.waitSignal(window.listing_finished, timeout=5000):
            window.open_path(archive)
        assert window.notice.isVisible() and window.engine_button.isVisible()
    window.wait_for_jobs()
