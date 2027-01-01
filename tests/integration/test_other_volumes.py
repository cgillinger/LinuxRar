"""Volumes of 7z and ZIP with the real 7z, through the router as the window uses it."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar.backend import RarBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core import volumes
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    ExtractOptions,
    JobControl,
)

pytestmark = pytest.mark.skipif(
    not (shutil.which("7z") or shutil.which("7zz")), reason="7z is not installed"
)

_MB = 1 << 20


@pytest.fixture
def backend() -> Backends:
    return Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "payload.bin").write_bytes(os.urandom(2 * _MB + _MB // 2))
    (folder / "å.txt").write_text("hej")
    return folder


def _create(backend: Backends, archive: Path, source: Path, **settings: object) -> None:
    options = CreateOptions(archive, sorted(source.iterdir()), volume_bytes=_MB, **settings)  # type: ignore[arg-type]
    report = backend.create(options, lambda _: None, JobControl())
    assert report.ok, report.problems


def _extract(backend: Backends, archive: Path, to: Path, **settings: object) -> None:
    options = ExtractOptions(archive, to, **settings)  # type: ignore[arg-type]
    report = backend.extract(options, lambda _: None, JobControl(), lambda _: None)
    assert report.ok, report.problems


def _same(source: Path, out: Path) -> None:
    for path in source.iterdir():
        assert (out / path.name).read_bytes() == path.read_bytes()


@pytest.mark.parametrize("suffix", ["7z", "zip"])
@pytest.mark.parametrize("password", [None, "s3cret pw"])
def test_a_set_is_written_and_read(
    backend: Backends, source: Path, tmp_path: Path, suffix: str, password: str | None
) -> None:
    folder = tmp_path / "out"
    folder.mkdir()
    _create(backend, folder / f"set.{suffix}", source, password=password, test_after=True)
    parts = [folder / f"set.{suffix}.{n:03}" for n in (1, 2, 3)]
    assert sorted(folder.iterdir()) == parts
    assert all(backend.can_open(part) for part in parts)
    assert volumes.first(parts[2]) == parts[0]
    listing = backend.list_archive(parts[0], password)
    assert listing.volume
    assert listing.format_name == f"{suffix}.001".upper()
    assert sorted(entry.path for entry in listing.entries) == ["payload.bin", "å.txt"]
    assert all(entry.encrypted == bool(password) for entry in listing.entries)
    if password and suffix == "zip":
        shown = subprocess.run(
            ["7z", "l", "-slt", f"-p{password}", str(parts[0])], capture_output=True, text=True
        ).stdout
        assert "AES-256" in shown
    _extract(backend, parts[0], tmp_path / "unpacked", password=password)
    _same(source, tmp_path / "unpacked")


@pytest.mark.parametrize("suffix", ["7z", "zip"])
def test_a_left_over_part_is_not_mixed_in(
    backend: Backends, source: Path, tmp_path: Path, suffix: str
) -> None:
    stale = tmp_path / f"set.{suffix}.004"
    stale.write_bytes(b"old")
    with pytest.raises(ArchiveError) as raised:
        _create(backend, tmp_path / f"set.{suffix}", source)
    assert raised.value.kind is ErrorKind.CREATE
    assert sorted(tmp_path.iterdir()) == [stale, source]


def test_zip_volumes_need_7z(source: Path, tmp_path: Path) -> None:
    without = Backends(RarBackend(), LibarchiveBackend())
    with pytest.raises(ArchiveError) as raised:
        _create(without, tmp_path / "set.zip", source)
    assert raised.value.kind is ErrorKind.USAGE


def test_a_zip_comment_cannot_be_set_on_volumes(
    backend: Backends, source: Path, tmp_path: Path
) -> None:
    with pytest.raises(ArchiveError) as raised:
        _create(backend, tmp_path / "set.zip", source, comment="hello")
    assert raised.value.kind is ErrorKind.USAGE


@pytest.mark.parametrize("suffix", ["7z", "zip"])
def test_sources_are_deleted_after_a_set(
    backend: Backends, source: Path, tmp_path: Path, suffix: str
) -> None:
    _create(backend, tmp_path / f"set.{suffix}", source, after=AfterArchiving.DELETE)
    assert not list(source.glob("*"))


def test_the_whole_set_is_deleted_after_extracting(
    backend: Backends, source: Path, tmp_path: Path
) -> None:
    _create(backend, tmp_path / "set.7z", source)
    _extract(backend, tmp_path / "set.7z.001", tmp_path / "unpacked", delete_archive=True)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["source", "unpacked"]


def test_a_missing_volume_is_named(backend: Backends, source: Path, tmp_path: Path) -> None:
    _create(backend, tmp_path / "set.7z", source)
    (tmp_path / "set.7z.002").unlink()
    with pytest.raises(ArchiveError):
        backend.list_archive(tmp_path / "set.7z.001")
    assert volumes.missing_for(tmp_path / "set.7z.001", reported=False) == "set.7z.002"


@pytest.mark.skipif(not shutil.which("zip"), reason="Info-ZIP is not installed")
def test_a_split_zip_made_by_info_zip(backend: Backends, source: Path, tmp_path: Path) -> None:
    made = tmp_path / "made"
    made.mkdir()
    subprocess.run(
        ["zip", "-q", "-s", "1m", str(made / "set.zip"), "payload.bin", "å.txt"],
        cwd=source,
        check=True,
    )
    first, last = made / "set.z01", made / "set.zip"
    assert first.exists()
    assert backend.can_open(first)
    assert volumes.first(first) == last
    listing = backend.list_archive(last)
    assert listing.volume
    assert listing.format_name == "ZIP.Z01"
    _extract(backend, last, tmp_path / "unpacked", delete_archive=True)
    _same(source, tmp_path / "unpacked")
    assert not list(made.iterdir())
