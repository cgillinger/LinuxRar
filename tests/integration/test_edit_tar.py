"""Changing TAR archives: what is not edited comes out entry for entry the same."""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path

import pytest

from day41.backends.base import Capability
from day41.backends.libarchive.backend import LibarchiveBackend
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import CreateOptions, JobControl, UpdateMode

BACKEND = LibarchiveBackend()
KINDS = [("tar", ""), ("tar.gz", "gz"), ("tar.bz2", "bz2"), ("tar.xz", "xz"), ("tar.zst", "zst")]
MAGIC = {"tar.gz": b"\x1f\x8b", "tar.bz2": b"BZh", "tar.xz": b"\xfd7zXZ", "tar.zst": b"\x28\xb5"}
MTIME = 1_600_000_000


def _quiet(_: object) -> None:
    pass


def _add(
    tar: tarfile.TarFile,
    name: str,
    data: bytes = b"",
    kind: bytes = tarfile.REGTYPE,
    link: str = "",
    mode: int = 0o640,
    pax: dict[str, str] | None = None,
) -> None:
    info = tarfile.TarInfo(name)
    info.type, info.linkname, info.mode, info.size = kind, link, mode, len(data)
    info.uid, info.gid, info.uname, info.gname = 1234, 5678, "anna", "staff"
    info.mtime = MTIME + len(name)
    info.pax_headers = pax or {}
    tar.addfile(info, io.BytesIO(data) if data else None)


def _make(path: Path, mode: str, form: int = tarfile.PAX_FORMAT) -> None:
    with tarfile.open(path, f"w:{mode}", format=form) as tar:  # type: ignore[call-overload]
        _add(tar, "dir", kind=tarfile.DIRTYPE, mode=0o750)
        _add(tar, "dir/åäö.txt", b"nordic" * 100)
        _add(tar, "run.sh", b"#!/bin/sh\n", mode=0o755)
        _add(tar, "gone.txt", b"gone")
        _add(tar, "soft", kind=tarfile.SYMTYPE, link="run.sh", mode=0o777)
        _add(tar, "hard", kind=tarfile.LNKTYPE, link="run.sh", mode=0o755)
        _add(tar, "pipe", kind=tarfile.FIFOTYPE)
        if form == tarfile.PAX_FORMAT:
            _add(tar, "tagged", b"t", pax={"SCHILY.xattr.user.note": "kept"})


def _read(path: Path) -> dict[str, tuple[object, ...]]:
    found = {}
    with tarfile.open(path) as tar:
        for info in tar:
            data = tar.extractfile(info).read() if info.isreg() else None  # type: ignore[union-attr]
            xattr = info.pax_headers.get("SCHILY.xattr.user.note")
            owner = (info.uid, info.gid, info.uname, info.gname)
            found[info.name] = (info.type, info.mode, owner, info.mtime, info.linkname, data, xattr)
    return found


def _made(tmp_path: Path, suffix: str, mode: str, form: int = tarfile.PAX_FORMAT) -> Path:
    if mode == "zst":
        pytest.importorskip("compression.zstd")
    path = tmp_path / f"a.{suffix}"
    _make(path, mode, form)
    path.chmod(0o604)
    return path


def _sound(path: Path, suffix: str) -> None:
    assert path.read_bytes().startswith(MAGIC.get(suffix, b"dir"))
    assert path.stat().st_mode & 0o777 == 0o604
    assert [p.name for p in path.parent.iterdir() if p.name.startswith(".day41")] == []


@pytest.mark.parametrize(("suffix", "mode"), KINDS)
def test_delete(tmp_path: Path, suffix: str, mode: str) -> None:
    path = _made(tmp_path, suffix, mode)
    before = _read(path)
    listing = BACKEND.list_archive(path)
    assert BACKEND.abilities(listing.format_name) & Capability.EDIT

    BACKEND.delete(path, ["gone.txt"], None, _quiet, JobControl())

    del before["gone.txt"]
    assert _read(path) == before
    _sound(path, suffix)


@pytest.mark.parametrize("form", [tarfile.PAX_FORMAT, tarfile.GNU_FORMAT, tarfile.USTAR_FORMAT])
def test_rename_keeps_content_and_moves_hard_links(tmp_path: Path, form: int) -> None:
    path = _made(tmp_path, "tar.gz", "gz", form)
    before = _read(path)

    BACKEND.rename(path, "run.sh", "bin/start.sh", None, _quiet, JobControl())
    BACKEND.rename(path, "dir", "folder", None, _quiet, JobControl())

    before["bin/start.sh"] = before.pop("run.sh")
    before["folder"] = before.pop("dir")
    before["folder/åäö.txt"] = before.pop("dir/åäö.txt")
    link = list(before["hard"])
    link[4] = "bin/start.sh"
    before["hard"] = tuple(link)
    assert _read(path) == before
    _sound(path, "tar.gz")


def test_dot_slash_and_a_name_that_is_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "a.tar"
    with tarfile.open(path, "w", format=tarfile.GNU_FORMAT, errors="surrogateescape") as tar:
        _add(tar, ".", kind=tarfile.DIRTYPE, mode=0o700)
        _add(tar, "./a", b"a")
        _add(tar, "./latin-\udce5", b"b")
        _add(tar, "./x", b"x")

    BACKEND.delete(path, ["x"], None, _quiet, JobControl())
    BACKEND.rename(path, "a", "z", None, _quiet, JobControl())

    with tarfile.open(path, errors="surrogateescape") as tar:
        assert tar.getnames() == [".", "./z", "./latin-\udce5"]


def test_sparse_file_keeps_its_content(tmp_path: Path) -> None:
    source = tmp_path / "sparse"
    with source.open("wb") as stream:
        stream.write(b"start")
        stream.seek(5 << 20)
        stream.write(b"end")
    (tmp_path / "x").write_bytes(b"x")
    path = tmp_path / "a.tar.gz"
    options = CreateOptions(archive=path, sources=[source, tmp_path / "x"])
    BACKEND.create(options, _quiet, JobControl())
    (tmp_path / "x").write_bytes(b"newer")

    BACKEND.delete(path, ["x"], None, _quiet, JobControl())

    with tarfile.open(path) as tar:
        assert tar.extractfile("sparse").read() == source.read_bytes()  # type: ignore[union-attr]


def test_a_hard_link_keeps_what_it_leads_to(tmp_path: Path) -> None:
    path = _made(tmp_path, "tar", "")
    original = path.read_bytes()

    with pytest.raises(ArchiveError) as error:
        BACKEND.delete(path, ["run.sh"], None, _quiet, JobControl())

    assert error.value.kind is ErrorKind.USAGE
    assert path.read_bytes() == original


def test_damaged_and_cancelled_leave_the_original(tmp_path: Path) -> None:
    path = _made(tmp_path, "tar.gz", "gz")
    cancelled = JobControl()
    cancelled.stop()
    original = path.read_bytes()
    with pytest.raises(ArchiveError):
        BACKEND.delete(path, ["gone.txt"], None, _quiet, cancelled)
    assert path.read_bytes() == original

    path.write_bytes(original[:-8] + b"\0" * 8)  # the checksum of gzip
    broken = path.read_bytes()
    with pytest.raises(ArchiveError):
        BACKEND.delete(path, ["gone.txt"], None, _quiet, JobControl())
    assert path.read_bytes() == broken
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(("suffix", "mode"), KINDS)
def test_add_and_replace(tmp_path: Path, suffix: str, mode: str) -> None:
    path = _made(tmp_path, suffix, mode)
    before = _read(path)
    sources = tmp_path / "in"
    sources.mkdir()
    (sources / "new.txt").write_bytes(b"new")
    (sources / "gone.txt").write_bytes(b"replaced")
    options = CreateOptions(
        archive=path,
        sources=[sources / "new.txt", sources / "gone.txt"],
        update_mode=UpdateMode.ADD_REPLACE,
    )

    BACKEND.create(options, _quiet, JobControl())

    after = _read(path)
    assert after.pop("new.txt")[5] == b"new"
    assert after.pop("gone.txt")[5] == b"replaced"
    del before["gone.txt"]
    assert after == before
    assert os.stat(sources / "new.txt").st_size == 3
    assert path.read_bytes().startswith(MAGIC.get(suffix, b"dir"))


def test_add_into_a_folder_and_delete_the_sources(tmp_path: Path) -> None:
    path = _made(tmp_path, "tar.xz", "xz")
    source = tmp_path / "in.txt"
    source.write_bytes(b"in")
    from day41.core.operations import AfterArchiving

    options = CreateOptions(
        archive=path,
        sources=[source],
        into="dir",
        update_mode=UpdateMode.ADD_REPLACE,
        after=AfterArchiving.DELETE,
    )

    report = BACKEND.create(options, _quiet, JobControl())

    assert report.ok and not report.problems
    assert _read(path)["dir/in.txt"][5] == b"in"
    assert not source.exists()
