"""Self-extractors with the real engine and RARLAB's real Linux module.

DAY41_RAR_PACKAGE  a real rarlinux-x64-*.tar.gz, which holds rar/default.sfx
"""

import hashlib
import os
import stat
import tarfile
from pathlib import Path

import pytest

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar import engine as engines
from day41.backends.rar import sandbox
from day41.backends.rar.backend import RarBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    CreateOptions,
    ExtractOptions,
    JobControl,
    Overwrite,
    Progress,
)
from day41.license.api import LicenseState
from day41.ui.main_window import MainWindow
from day41.ui.sfx import ConvertDialog

PACKAGE = os.environ.get("DAY41_RAR_PACKAGE", "")
pytestmark = [
    pytest.mark.engine,
    pytest.mark.skipif(not PACKAGE, reason="DAY41_RAR_PACKAGE is not set"),
]
PASSWORD = "hemligt lösenord 9Q"


class Fixed:
    def state(self) -> LicenseState:
        return LicenseState(registered=False, day=1)

    def import_key(self, source: Path) -> LicenseState:
        raise NotImplementedError


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> RarBackend:
    """With the module where the installer puts it, inside the private home."""
    try:
        found = engines.locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not found.can_write:
        pytest.skip("only unrar found; these tests need rar")
    monkeypatch.setenv("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    folder = engines.private_folder()
    folder.mkdir(parents=True)
    with tarfile.open(PACKAGE) as package:
        data = package.extractfile("rar/default.sfx")
        assert data is not None
        (folder / "default.sfx").write_bytes(data.read())
    return RarBackend(found, Fixed())


def ignore(progress: Progress) -> None:
    pass


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make(backend: RarBackend, tmp_path: Path, **options: object) -> Path:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.txt").write_bytes(b"hello\n")
    (source / "räka b").write_bytes(bytes(range(256)) * 400)
    folder = tmp_path / "set"
    folder.mkdir()
    job = CreateOptions(folder / "x.rar", sorted(source.iterdir()), **options)  # type: ignore[arg-type]
    backend.create(job, ignore, JobControl())
    return folder / "x.rar"


def convert(
    backend: RarBackend, archive: Path, password: str | None = None, executable: bool = False
) -> Path:
    report = backend.convert_sfx(archive, executable, password, ignore, JobControl())
    assert report.ok and report.output is not None
    return report.output


def remove(backend: RarBackend, archive: Path, password: str | None = None) -> Path:
    report = backend.remove_sfx(archive, password, ignore, JobControl())
    assert report.ok and report.output is not None
    return report.output


def contents(listing: ArchiveListing) -> list[tuple[object, ...]]:
    return sorted(
        (e.path, e.size, e.packed_size, e.crc, e.mtime_ns, e.attributes, e.encrypted)
        for e in listing.entries
    )


def extracted(backend: RarBackend, archive: Path, into: Path) -> dict[str, bytes]:
    options = ExtractOptions(archive, into, overwrite=Overwrite.REPLACE, password=None)
    backend.extract(options, ignore, JobControl(), lambda conflict: None)
    return {p.name: p.read_bytes() for p in into.iterdir()}


def test_there_and_back(
    backend: RarBackend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = make(backend, tmp_path, comment="en kommentar", recovery_percent=3)
    before = digest(archive)
    run = sandbox.runner.run
    ran: list[str] = []

    def spy(argv, **options):  # type: ignore[no-untyped-def]
        ran.append(argv[0])
        return run(argv, **options)

    monkeypatch.setattr(sandbox.runner, "run", spy)

    made = convert(backend, archive)
    assert made == archive.with_name("x.sfx")
    assert made.read_bytes().startswith(b"\x7fELF")
    assert made.stat().st_mode & 0o111 == 0
    assert backend.sfx_state(made) is True and backend.sfx_state(archive) is False
    back = remove(backend, made)
    assert back == archive.with_name("x-1.rar")
    assert backend.sfx_state(back) is False
    assert digest(archive) == before, "the source is kept as it was"
    # Only the engine was ever started: the self-extractor was never run.
    assert ran and set(ran) == {str(backend.engine.path)}

    first, second, third = (backend.list_archive(p) for p in (archive, made, back))
    assert first.recovery_record and not second.recovery_record, "as the dialog says"
    assert contents(first) == contents(second) == contents(third)
    assert first.comment == second.comment == third.comment != ""
    assert extracted(backend, back, tmp_path / "out") == extracted(
        backend, archive, tmp_path / "original"
    )
    # rar may rewrite the main header once; after that a round trip is exact.
    again = remove(backend, convert(backend, back))
    assert digest(again) == digest(back)
    assert sorted(p.name for p in archive.parent.iterdir()) == [
        "x-1-1.rar",
        "x-1.rar",
        "x-1.sfx",
        "x.rar",
        "x.sfx",
    ]


def test_never_overwrites(backend: RarBackend, tmp_path: Path) -> None:
    archive = make(backend, tmp_path)
    for name in ("x.sfx", "x-1.sfx"):
        archive.with_name(name).write_bytes(b"mine")
    assert convert(backend, archive).name == "x-2.sfx"
    assert archive.with_name("x.sfx").read_bytes() == b"mine"
    assert archive.with_name("x-1.sfx").read_bytes() == b"mine"
    # Removing from "x-2.sfx" takes the free name, not the source's.
    before = digest(archive)
    assert remove(backend, archive.with_name("x-2.sfx")).name == "x-2.rar"
    assert digest(archive) == before


def test_sfx_named_like_an_archive(backend: RarBackend, tmp_path: Path) -> None:
    archive = make(backend, tmp_path)
    odd = convert(backend, archive).rename(archive.with_name("odd.rar"))
    before = digest(odd)
    assert remove(backend, odd).name == "odd-1.rar"
    assert digest(odd) == before


def test_executable_and_private_source(backend: RarBackend, tmp_path: Path) -> None:
    archive = make(backend, tmp_path)
    archive.chmod(0o644)
    assert stat.S_IMODE(convert(backend, archive, executable=True).stat().st_mode) == 0o755
    archive.chmod(0o600)
    assert stat.S_IMODE(convert(backend, archive).stat().st_mode) == 0o600
    assert stat.S_IMODE(convert(backend, archive, executable=True).stat().st_mode) == 0o700


@pytest.mark.parametrize("names", [False, True])
def test_encrypted(backend: RarBackend, tmp_path: Path, names: bool) -> None:
    archive = make(backend, tmp_path, password=PASSWORD, encrypt_names=names)
    for password, kind in (
        (None, ErrorKind.PASSWORD_REQUIRED),
        ("fel", ErrorKind.WRONG_PASSWORD),
    ):
        with pytest.raises(ArchiveError) as caught:
            convert(backend, archive, password)
        assert caught.value.kind is kind
        assert os.listdir(archive.parent) == ["x.rar"], "nothing is left behind"
    made = convert(backend, archive, PASSWORD)
    back = remove(backend, made, PASSWORD)
    listing = backend.list_archive(back, PASSWORD)
    assert listing.headers_encrypted is names
    assert contents(listing) == contents(backend.list_archive(archive, PASSWORD))


def test_refused(backend: RarBackend, tmp_path: Path) -> None:
    archive = make(backend, tmp_path)
    made = convert(backend, archive)
    for call, path in ((convert, made), (remove, archive)):
        with pytest.raises(ArchiveError) as caught:
            call(backend, path)
        assert caught.value.kind is ErrorKind.USAGE
    other = tmp_path / "other"
    other.write_bytes(b"#!/bin/sh\nexit 0\n")
    assert backend.sfx_state(other) is None


def test_volumes_refused(backend: RarBackend, tmp_path: Path) -> None:
    make(backend, tmp_path, volume_bytes=40_000, level=0)
    folder = tmp_path / "set"
    before = sorted(os.listdir(folder))
    assert len(before) > 1
    with pytest.raises(ArchiveError) as caught:
        convert(backend, folder / before[0])
    assert caught.value.kind is ErrorKind.USAGE
    assert sorted(os.listdir(folder)) == before


def test_damaged_is_not_delivered(backend: RarBackend, tmp_path: Path) -> None:
    archive = make(backend, tmp_path, level=0)
    data = bytearray(archive.read_bytes())
    data[len(data) // 2] ^= 0xFF
    archive.write_bytes(data)
    with pytest.raises(ArchiveError):
        convert(backend, archive)
    assert os.listdir(archive.parent) == ["x.rar"]


def test_in_the_window(backend: RarBackend, tmp_path: Path, qtbot) -> None:  # type: ignore[no-untyped-def]
    """The real router: the command is offered, runs as a job and the list follows."""
    archive = make(backend, tmp_path)
    router = Backends(backend, SevenZipBackend(), LibarchiveBackend())
    window = MainWindow(router, license_service=Fixed(), temp_root=tmp_path / "temp")
    qtbot.addWidget(window)
    window.show()
    with qtbot.waitSignal(window.listing_finished, timeout=10000):
        window.open_path(archive.parent)
    window.view.selectRow(window.model.row_of("x.rar"))
    qtbot.waitUntil(window.sfx_action.isEnabled, timeout=10000)
    assert window.sfx_action.isVisible()
    window.sfx_action.trigger()
    next(d for d in window.findChildren(ConvertDialog)).accept()
    qtbot.waitUntil(lambda: window.model.row_of("x.sfx") >= 0, timeout=20000)
    assert archive.with_name("x.sfx").stat().st_mode & 0o111 == 0
    window.wait_for_jobs(10)
