"""Repair and recovery with the real engine."""

import hashlib
import os
import random
import threading
from pathlib import Path

import pytest

from day41.backends.base import Capability
from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import RarEngine, locate
from day41.core import volumes as core_volumes
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    CreateOptions,
    JobControl,
    Progress,
    ReconstructReport,
    RepairOptions,
    RepairReport,
    RepairResult,
    VolumeRepairReport,
)
from day41.license.api import LicenseState

pytestmark = pytest.mark.engine

PASSWORD = "hemligt lösenord 9Q"
NAMES = ["a", "räksmörgås", "c"]
SIZE = 100_000


@pytest.fixture(scope="module")
def engine() -> RarEngine:
    try:
        found = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not found.can_write:
        pytest.skip("only unrar found; these tests need rar")
    return found


class Fixed:
    def __init__(self, day: int) -> None:
        self.day = day

    def state(self) -> LicenseState:
        return LicenseState(registered=False, day=self.day)

    def import_key(self, source: Path) -> LicenseState:
        raise NotImplementedError


@pytest.fixture
def backend(engine: RarEngine) -> RarBackend:
    return RarBackend(engine, Fixed(1))


def ignore(progress: Progress) -> None:
    pass


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(folder: Path) -> dict[str, str]:
    return {p.name: digest(p) if p.is_file() else "folder" for p in folder.iterdir()}


def archive_of(
    backend: RarBackend,
    tmp_path: Path,
    names: list[str] = NAMES,
    size: int = SIZE,
    **options: object,
) -> Path:
    source = tmp_path / "src"
    source.mkdir()
    for number, name in enumerate(names):
        (source / name).write_bytes(random.Random(number).randbytes(size))
    folder = tmp_path / "set"
    folder.mkdir()
    job = CreateOptions(
        folder / "x.rar",
        [source / name for name in names],
        level=0,
        **options,  # type: ignore[arg-type]
    )
    assert backend.create(job, ignore, JobControl()).ok
    return folder / "x.rar"


def damage(path: Path, offset: int, length: int) -> None:
    data = bytearray(path.read_bytes())
    data[offset : offset + length] = bytes(b ^ 0xA5 for b in data[offset : offset + length])
    path.write_bytes(data)


def repair(backend: RarBackend, archive: Path, password: str | None = None) -> RepairReport:
    """Repair, check that the original is untouched and that saved files are right."""
    before = snapshot(archive.parent)
    out = archive.parent.parent / "fixed"
    report = backend.repair(RepairOptions(archive, out, password), ignore, JobControl())
    assert snapshot(archive.parent) == before
    if report.result is RepairResult.NOTHING:
        assert report.output is None and os.listdir(out) == []
        return report
    assert report.output is not None and os.listdir(out) == [report.output.name]
    check = archive.parent.parent / "check"
    from day41.core.operations import ExtractOptions, Overwrite

    job = ExtractOptions(report.output, check, overwrite=Overwrite.REPLACE, password=password)
    backend.extract(job, ignore, JobControl(), lambda _: None)
    for name in report.intact:
        assert digest(check / name) == digest(archive.parent.parent / "src" / name)
    return report


@pytest.mark.parametrize(
    "options",
    [{}, {"solid": True}, {"password": PASSWORD}, {"password": PASSWORD, "encrypt_names": True}],
    ids=["plain", "solid", "data", "headers"],
)
def test_repair_with_record(
    backend: RarBackend, tmp_path: Path, options: dict[str, object]
) -> None:
    archive = archive_of(backend, tmp_path, recovery_percent=5, **options)
    damage(archive, 150_000, 2000)
    report = repair(backend, archive, options.get("password"))  # type: ignore[arg-type]
    assert report.result is RepairResult.COMPLETE
    assert report.had_recovery_record and report.blocks_recovered > 0
    assert sorted(report.intact) == sorted(NAMES)
    assert report.damaged == report.lost == []
    assert report.output is not None and report.output.name == "fixed.x.rar"


def test_scattered_damage_and_second_output(backend: RarBackend, tmp_path: Path) -> None:
    archive = archive_of(backend, tmp_path, recovery_percent=5)
    for offset in (20_000, 120_000, 250_000):
        damage(archive, offset, 16)
    assert repair(backend, archive).result is RepairResult.COMPLETE
    again = backend.repair(RepairOptions(archive, tmp_path / "fixed"), ignore, JobControl())
    assert again.output is not None and again.output.name == "fixed.x(1).rar"


@pytest.mark.parametrize("record", [None, 5])
def test_too_much_damage(backend: RarBackend, tmp_path: Path, record: int | None) -> None:
    archive = archive_of(backend, tmp_path, recovery_percent=record)
    damage(archive, 130_000, 40_000)
    report = repair(backend, archive)
    assert report.result is RepairResult.PARTIAL
    assert sorted(report.intact) == ["a", "c"]
    assert report.damaged + report.lost == ["räksmörgås"]
    assert report.had_recovery_record == (record is not None)
    assert report.worst is ErrorKind.CHECKSUM


@pytest.mark.parametrize("record", [None, 5])
def test_truncated(backend: RarBackend, tmp_path: Path, record: int | None) -> None:
    archive = archive_of(backend, tmp_path, recovery_percent=record)
    archive.write_bytes(archive.read_bytes()[:220_000])
    report = repair(backend, archive)
    assert report.result is RepairResult.PARTIAL
    assert sorted(report.intact) == ["a", "räksmörgås"]


@pytest.mark.parametrize("record", [None, 5])
def test_damaged_header(backend: RarBackend, tmp_path: Path, record: int | None) -> None:
    archive = archive_of(backend, tmp_path, recovery_percent=record)
    offset = archive.read_bytes().index("räksmörgås".encode())
    damage(archive, offset - 4, 8)
    report = repair(backend, archive)
    if record:
        assert report.result is RepairResult.COMPLETE
        assert sorted(report.intact) == sorted(NAMES)
    else:
        assert report.result is RepairResult.PARTIAL
        assert "räksmörgås" not in report.intact and {"a", "c"} <= set(report.intact)


@pytest.mark.parametrize("record", [None, 5])
def test_undamaged(backend: RarBackend, tmp_path: Path, record: int | None) -> None:
    report = repair(backend, archive_of(backend, tmp_path, recovery_percent=record))
    assert report.result is RepairResult.COMPLETE and sorted(report.intact) == sorted(NAMES)


def test_not_an_archive(backend: RarBackend, tmp_path: Path) -> None:
    (tmp_path / "set").mkdir()
    (tmp_path / "set/j.rar").write_bytes(random.Random(1).randbytes(3000))
    assert repair(backend, tmp_path / "set/j.rar").result is RepairResult.NOTHING


@pytest.mark.parametrize("hide", [False, True])
def test_repair_passwords(backend: RarBackend, tmp_path: Path, hide: bool) -> None:
    archive = archive_of(
        backend, tmp_path, recovery_percent=5, password=PASSWORD, encrypt_names=hide
    )
    damage(archive, 150_000, 2000)
    for password, kind in ((None, ErrorKind.PASSWORD_REQUIRED), ("fel", ErrorKind.WRONG_PASSWORD)):
        with pytest.raises(ArchiveError) as caught:
            backend.repair(RepairOptions(archive, tmp_path / "o", password), ignore, JobControl())
        assert caught.value.kind is kind, caught.value
    assert not (tmp_path / "o").exists() or os.listdir(tmp_path / "o") == []


def volumes(backend: RarBackend, tmp_path: Path, rev: int = 2, **options: object) -> Path:
    archive = archive_of(
        backend,
        tmp_path,
        ["big"],
        450_000,
        volume_bytes=150_000,
        recovery_volumes=rev or None,
        **options,
    )
    return archive.parent


def rebuild(backend: RarBackend, volume: Path, password: str | None = None) -> ReconstructReport:
    return backend.reconstruct(volume, password, ignore, JobControl())


@pytest.mark.parametrize(
    "lost,start",
    [
        (["x.part2.rar"], "x.part1.rar"),
        (["x.part1.rar"], "x.part1.rev"),
        (["x.part1.rar", "x.part3.rar"], "x.part4.rar"),
    ],
)
def test_missing_volumes(backend: RarBackend, tmp_path: Path, lost: list[str], start: str) -> None:
    folder = volumes(backend, tmp_path)
    before = snapshot(folder)
    expected = [f"x.part{n}.rar" for n in (1, 2, 3, 4)] + ["x.part1.rev", "x.part2.rev"]
    assert sorted(before) == sorted(expected)
    for name in lost:
        (folder / name).unlink()
    report = rebuild(backend, folder / start)
    assert report.complete and sorted(p.name for p in report.restored) == lost
    assert report.set_aside == []
    assert snapshot(folder) == before


@pytest.mark.parametrize("password", [None, PASSWORD])
def test_damaged_volume_and_older_bad_file(
    backend: RarBackend, tmp_path: Path, password: str | None
) -> None:
    folder = volumes(backend, tmp_path, password=password)
    good = snapshot(folder)
    damage(folder / "x.part2.rar", 50_000, 100)
    broken = digest(folder / "x.part2.rar")
    (folder / "x.part2.rar.bad").write_text("older")
    (folder / "xx.part2.rar").write_text("another set")
    report = rebuild(backend, folder / "x.part3.rar", password)
    assert [p.name for p in report.restored] == ["x.part2.rar"]
    assert [p.name for p in report.set_aside] == ["x.part2.rar.bad(1)"]
    now = snapshot(folder)
    assert now.pop("x.part2.rar.bad(1)") == broken
    assert (folder / "x.part2.rar.bad").read_text() == "older"
    assert now.pop("x.part2.rar.bad") and now.pop("xx.part2.rar")
    assert now == good


def test_damaged_rev_is_not_needed(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path)
    original = digest(folder / "x.part2.rar")
    (folder / "x.part2.rar").unlink()
    damage(folder / "x.part1.rev", 1000, 100)
    rebuild(backend, folder / "x.part1.rar")
    assert digest(folder / "x.part2.rar") == original


@pytest.mark.parametrize("case", ["too few", "damaged rev", "no rev"])
def test_cannot_reconstruct(backend: RarBackend, tmp_path: Path, case: str) -> None:
    folder = volumes(backend, tmp_path, rev=1)
    (folder / "x.part2.rar").unlink()
    if case == "too few":
        damage(folder / "x.part3.rar", 50_000, 100)
    elif case == "damaged rev":
        damage(folder / "x.part1.rev", 1000, 100)
    else:
        (folder / "x.part1.rev").unlink()
    before = snapshot(folder)
    with pytest.raises(ArchiveError) as caught:
        rebuild(backend, folder / "x.part1.rar")
    assert caught.value.kind is (ErrorKind.NO_FILES if case == "no rev" else ErrorKind.CHECKSUM)
    assert "recovery volumes" in caught.value.detail
    assert snapshot(folder) == before


def test_protect(backend: RarBackend, tmp_path: Path) -> None:
    archive = archive_of(backend, tmp_path, password=PASSWORD, encrypt_names=True)
    archive.chmod(0o640)
    assert backend.protect(archive, 5, PASSWORD, ignore, JobControl()).ok
    assert backend.list_archive(archive, PASSWORD).recovery_record
    assert archive.stat().st_mode & 0o777 == 0o640
    assert os.listdir(archive.parent) == ["x.rar"]
    damage(archive, 150_000, 2000)
    assert repair(backend, archive, PASSWORD).result is RepairResult.COMPLETE


def test_protect_refuses(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path)
    locked = folder / "l.rar"
    job = CreateOptions(locked, [tmp_path / "src/big"])
    backend.create(job, ignore, JobControl())
    import subprocess

    subprocess.run(
        [str(backend.engine.path), "k", "-cfg-", "-idq", "--", str(locked)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    (folder / "j.rar").write_bytes(b"not an archive")
    before = snapshot(folder)
    for name, kind in (
        ("l.rar", ErrorKind.LOCKED),
        ("x.part1.rar", ErrorKind.USAGE),
        ("j.rar", ErrorKind.BAD_ARCHIVE),
    ):
        with pytest.raises(ArchiveError) as caught:
            backend.protect(folder / name, 5, None, ignore, JobControl())
        assert caught.value.kind is kind, caught.value
    assert snapshot(folder) == before


@pytest.mark.parametrize("job", ["repair", "reconstruct", "protect"])
def test_pause_then_cancel(backend: RarBackend, tmp_path: Path, job: str) -> None:
    if job == "reconstruct":
        folder = volumes(backend, tmp_path)
        (folder / "x.part2.rar").unlink()
        archive = folder / "x.part1.rar"
    else:
        archive = archive_of(
            backend, tmp_path, size=4_000_000, recovery_percent=5 if job == "repair" else None
        )
    before = snapshot(archive.parent)
    control = JobControl()
    calls: list[bool] = []

    def stop(progress: Progress) -> None:
        if not calls:
            calls.append(True)
            control.pause()
            threading.Timer(0.3, control.stop).start()

    with pytest.raises(ArchiveError) as caught:
        if job == "repair":
            backend.repair(RepairOptions(archive, tmp_path / "o"), stop, control)
        elif job == "reconstruct":
            backend.reconstruct(archive, None, stop, control)
        else:
            backend.protect(archive, 5, None, stop, control)
    assert calls and caught.value.kind is ErrorKind.CANCELLED
    assert snapshot(archive.parent) == before
    assert job != "repair" or os.listdir(tmp_path / "o") == []


def test_license_and_capabilities(engine: RarEngine, tmp_path: Path) -> None:
    good = RarBackend(engine, Fixed(1))
    assert Capability.REPAIR | Capability.RECOVERY_VOLUMES in good.capabilities
    late = RarBackend(engine, Fixed(41))
    archive = archive_of(good, tmp_path)
    assert late.protect(archive, 5, None, ignore, JobControl()).ok  # reminded, not blocked
    with pytest.raises(ArchiveError) as caught:
        good.create(
            CreateOptions(tmp_path / "y.rar", [archive], recovery_volumes=1), ignore, JobControl()
        )
    assert caught.value.kind is ErrorKind.USAGE


def volume_repair(
    backend: RarBackend, volume: Path, password: str | None = None
) -> VolumeRepairReport:
    """Repair a set and check that no file beside it was changed."""
    before = snapshot(volume.parent)
    out = volume.parent.parent / "out"
    report = backend.repair(RepairOptions(volume, out, password), ignore, JobControl())
    assert snapshot(volume.parent) == before
    assert isinstance(report, VolumeRepairReport)
    assert sorted(os.listdir(out)) == sorted(p.name for p in report.outputs)
    return report


@pytest.mark.parametrize(
    "options",
    [{}, {"password": PASSWORD}, {"password": PASSWORD, "encrypt_names": True}],
    ids=["plain", "data", "headers"],
)
def test_repair_volumes_one_by_one(
    backend: RarBackend, tmp_path: Path, options: dict[str, object]
) -> None:
    folder = volumes(backend, tmp_path, rev=0, recovery_percent=5, **options)
    password = options.get("password")
    clean = volume_repair(backend, folder / "x.part2.rar", password)  # type: ignore[arg-type]
    assert clean.complete and clean.ok and not clean.repaired and not clean.failed
    damage(folder / "x.part2.rar", 60_000, 1000)
    report = volume_repair(backend, folder / "x.part2.rar", password)  # type: ignore[arg-type]
    assert report.total == len(list(folder.iterdir()))
    assert report.repaired == ["x.part2.rar"] and report.failed == []
    assert report.complete and report.ok and not report.missing
    assert [p.name for p in report.outputs] == ["fixed.x.part2.rar"]
    # The copy, put in place, is a set that tests fine.
    report.outputs[0].replace(folder / "x.part2.rar")
    assert backend.test(folder / "x.part1.rar", password, ignore, JobControl()).ok  # type: ignore[arg-type]


def test_repair_volumes_partly(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path, rev=0, recovery_percent=5)
    damage(folder / "x.part1.rar", 60_000, 1000)
    damage(folder / "x.part2.rar", 30_000, 40_000)
    report = volume_repair(backend, folder / "x.part1.rar")
    assert report.repaired == ["x.part1.rar"] and report.failed == ["x.part2.rar"]
    assert not report.complete and report.worst is ErrorKind.CHECKSUM


def test_repair_volumes_with_one_missing(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path, rev=0, recovery_percent=5)
    (folder / "x.part2.rar").unlink()
    report = volume_repair(backend, folder / "x.part1.rar")
    assert report.missing == "x.part2.rar" and not report.complete and not report.ok


def old_style(folder: Path) -> Path:
    """RAR 7.30 makes no old-style names, so a set it made is renamed to them."""
    parts = sorted(folder.glob("x.part*.rar"))
    for number, part in enumerate(parts):
        part.rename(folder / ("x.rar" if number == 0 else f"x.r{number - 1:02}"))
    assert len(parts) > 2
    return folder / "x.rar"


def test_old_style_names(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path, rev=0, recovery_percent=5)
    first = old_style(folder)
    assert backend.list_archive(first).warnings == []
    assert backend.test(first, None, ignore, JobControl()).ok
    damage(folder / "x.r00", 60_000, 1000)
    report = volume_repair(backend, folder / "x.r01")
    assert report.repaired == ["x.r00"] and report.complete
    (folder / "x.r00").unlink()
    warnings = backend.list_archive(first).warnings
    assert any("volume is missing" in warning for warning in warnings)
    assert core_volumes.missing_for(first, reported=True) == "x.r00"


def test_old_style_reconstruction(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path)  # with two recovery volumes
    for rev in sorted(folder.glob("*.rev")):
        rev.unlink()
    first = old_style(folder)
    with pytest.raises(ArchiveError) as caught:
        rebuild(backend, first)
    assert caught.value.kind is ErrorKind.NO_FILES
    # Nothing here is a recovery volume that the engine can use with these names: it
    # must refuse and leave everything as it was.
    (folder / "x.rev").write_bytes(b"not a recovery volume")
    (folder / "x.r00").unlink()
    before = snapshot(folder)
    with pytest.raises(ArchiveError) as caught:
        rebuild(backend, first)
    assert caught.value.kind is ErrorKind.CHECKSUM
    assert snapshot(folder) == before


def test_repair_volumes_without_record(backend: RarBackend, tmp_path: Path) -> None:
    folder = volumes(backend, tmp_path, rev=0)
    clean = volume_repair(backend, folder / "x.part1.rar")
    assert clean.complete and clean.ok and not clean.failed and not clean.unprotected
    damage(folder / "x.part2.rar", 60_000, 1000)
    report = volume_repair(backend, folder / "x.part1.rar")
    assert not report.complete and not report.repaired and not report.failed
    assert "x.part2.rar" in report.unprotected
