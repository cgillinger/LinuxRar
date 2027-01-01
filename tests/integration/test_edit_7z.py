"""Changing 7z archives with the real 7z."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from day41.backends.base import Capability
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core.models import ArchiveEntry, ArchiveError, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    ExtractOptions,
    JobControl,
    UpdateMode,
)

pytestmark = pytest.mark.skipif(not (shutil.which("7z") or shutil.which("7zz")), reason="no 7z")

BACKEND = SevenZipBackend()
PASSWORD = "hemligt å -p"
FILES = {"a.txt": b"alpha" * 200, "b.txt": b"beta" * 300, "dir/c.txt": b"gamma" * 100}


def _quiet(_: object) -> None:
    pass


def _sources(tmp_path: Path) -> Path:
    folder = tmp_path / "in"
    for name, data in FILES.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    os.symlink("a.txt", folder / "link")
    return folder


def _made(tmp_path: Path, password: str | None = None, names: bool = False) -> Path:
    folder = _sources(tmp_path)
    path = tmp_path / "a.7z"
    options = CreateOptions(
        archive=path,
        sources=[folder / name for name in ("a.txt", "b.txt", "dir", "link")],
        solid=True,
        password=password,
        encrypt_names=names,
        follow_symlinks=False,
    )
    assert BACKEND.create(options, _quiet, JobControl()).ok
    return path


def _entries(path: Path, password: str | None = None) -> dict[str, ArchiveEntry]:
    found = BACKEND.list_archive(path, password).entries
    # Packed sizes move between the members of a solid block.
    return {
        e.path: ArchiveEntry(
            e.path, e.is_dir, e.size, None, e.mtime_ns, e.crc, e.attributes, e.encrypted
        )
        for e in found
    }


def _data(path: Path, tmp_path: Path, password: str | None = None) -> dict[str, bytes]:
    out = tmp_path / "out"
    shutil.rmtree(out, ignore_errors=True)
    options = ExtractOptions(archive=path, destination=out, password=password)
    assert BACKEND.extract(options, _quiet, JobControl(), lambda _: None).ok  # type: ignore[arg-type, return-value]
    return {
        str(p.relative_to(out)): p.read_bytes()
        for p in out.rglob("*")
        if p.is_file() and not p.is_symlink()
    }


def _leftovers(tmp_path: Path) -> list[str]:
    return [p.name for p in tmp_path.iterdir() if p.name.startswith(".day41")]


@pytest.mark.parametrize(
    ("password", "names"), [(None, False), (PASSWORD, False), (PASSWORD, True)]
)
def test_delete_rename_and_add(tmp_path: Path, password: str | None, names: bool) -> None:
    path = _made(tmp_path, password, names)
    assert BACKEND.abilities("7z") & Capability.EDIT
    before = _entries(path, password)

    BACKEND.delete(path, ["b.txt"], password, _quiet, JobControl())

    del before["b.txt"]
    assert _entries(path, password) == before

    BACKEND.rename(path, "dir", "folder", password, _quiet, JobControl())

    assert set(_entries(path, password)) == {"a.txt", "link", "folder", "folder/c.txt"}
    data = _data(path, tmp_path, password)
    assert data == {"a.txt": FILES["a.txt"], "folder/c.txt": FILES["dir/c.txt"]}

    before = _entries(path, password)
    new = tmp_path / "new.txt"
    new.write_bytes(b"new")
    options = CreateOptions(archive=path, sources=[new], password=password, solid=True)
    assert BACKEND.create(options, _quiet, JobControl()).ok

    after = _entries(path, password)
    assert after.pop("new.txt").encrypted is (password is not None)
    assert after == before
    if names:
        with pytest.raises(ArchiveError) as error:
            BACKEND.list_archive(path)
        assert error.value.kind is ErrorKind.PASSWORD_REQUIRED
    assert _leftovers(tmp_path) == []


@pytest.mark.parametrize("names", [False, True])
def test_wrong_or_missing_password_changes_nothing(tmp_path: Path, names: bool) -> None:
    path = _made(tmp_path, PASSWORD, names)
    original = path.read_bytes()
    for given, kind in ((None, ErrorKind.PASSWORD_REQUIRED), ("no", ErrorKind.WRONG_PASSWORD)):
        with pytest.raises(ArchiveError) as error:
            BACKEND.delete(path, ["b.txt"], given, _quiet, JobControl())
        assert error.value.kind is kind
    assert path.read_bytes() == original
    assert _leftovers(tmp_path) == []


def test_names_that_look_like_switches_and_masks(tmp_path: Path) -> None:
    path = _made(tmp_path)

    BACKEND.rename(path, "a.txt", "*", None, _quiet, JobControl())
    BACKEND.rename(path, "b.txt", "-o@x", None, _quiet, JobControl())
    BACKEND.delete(path, ["*"], None, _quiet, JobControl())

    assert set(_entries(path)) == {"-o@x", "dir", "dir/c.txt", "link"}


def test_names_that_start_with_at(tmp_path: Path) -> None:
    path = _made(tmp_path)

    BACKEND.rename(path, "a.txt", "@b.txt", None, _quiet, JobControl())
    BACKEND.rename(path, "@b.txt", "@c", None, _quiet, JobControl())

    assert set(_entries(path)) == {"@c", "b.txt", "dir", "dir/c.txt", "link"}
    assert _data(path, tmp_path)["@c"] == FILES["a.txt"]


def test_delete_folder_and_nothing_left(tmp_path: Path) -> None:
    path = _made(tmp_path)
    BACKEND.delete(path, ["dir"], None, _quiet, JobControl())
    assert set(_entries(path)) == {"a.txt", "b.txt", "link"}
    original = path.read_bytes()
    with pytest.raises(ArchiveError) as error:
        BACKEND.delete(path, ["a.txt", "b.txt", "link"], None, _quiet, JobControl())
    assert error.value.kind is ErrorKind.USAGE
    assert path.read_bytes() == original


def test_cancel_keeps_the_original(tmp_path: Path) -> None:
    path = _made(tmp_path)
    original = path.read_bytes()
    control = JobControl()
    control.stop()
    with pytest.raises(ArchiveError) as error:
        BACKEND.delete(path, ["a.txt"], None, _quiet, control)
    assert error.value.kind is ErrorKind.CANCELLED
    assert path.read_bytes() == original
    assert _leftovers(tmp_path) == []


def test_add_into_a_folder_synchronize_and_delete_sources(tmp_path: Path) -> None:
    path = _made(tmp_path)
    new = tmp_path / "new.txt"
    new.write_bytes(b"new")
    options = CreateOptions(
        archive=path,
        sources=[new],
        into="dir",
        update_mode=UpdateMode.ADD_REPLACE,
        after=AfterArchiving.DELETE,
    )

    report = BACKEND.create(options, _quiet, JobControl())

    assert report.ok and not report.problems
    assert not new.exists()
    assert _data(path, tmp_path)["dir/new.txt"] == b"new"

    folder = tmp_path / "in"
    (folder / "a.txt").write_bytes(b"changed and longer than before")
    os.unlink(folder / "b.txt")
    options = CreateOptions(
        archive=path,
        sources=[folder / "a.txt", folder / "dir"],
        update_mode=UpdateMode.SYNCHRONIZE,
        follow_symlinks=False,
    )
    BACKEND.create(options, _quiet, JobControl())

    assert _data(path, tmp_path) == {
        "a.txt": b"changed and longer than before",
        "dir/c.txt": FILES["dir/c.txt"],
    }


def test_skip_existing_adds_only_the_new(tmp_path: Path) -> None:
    path = _made(tmp_path)
    folder = tmp_path / "in"
    (folder / "dir/c.txt").write_bytes(b"not wanted")
    (folder / "dir/d.txt").write_bytes(b"wanted")
    options = CreateOptions(
        archive=path, sources=[folder / "dir"], update_mode=UpdateMode.SKIP_EXISTING
    )

    BACKEND.create(options, _quiet, JobControl())

    data = _data(path, tmp_path)
    assert data["dir/c.txt"] == FILES["dir/c.txt"]
    assert data["dir/d.txt"] == b"wanted"


def test_other_format_is_not_changed(tmp_path: Path) -> None:
    (tmp_path / "f").write_bytes(b"f")
    subprocess.run(["7z", "a", "x.zip", "f"], cwd=tmp_path, check=True, capture_output=True)
    with pytest.raises(ArchiveError):
        BACKEND.delete(tmp_path / "x.zip", ["f"], None, _quiet, JobControl())
