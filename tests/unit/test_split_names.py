"""The names of split 7z and ZIP sets."""

from __future__ import annotations

import struct
from pathlib import Path

from day41.core import split, volumes
from day41.ui.flows import one_per_set


def _touch(folder: Path, *names: str) -> list[Path]:
    for name in names:
        (folder / name).write_bytes(b"x")
    return [folder / name for name in names]


def _end_record(disk: int) -> bytes:
    return b"PK\x05\x06" + struct.pack("<H", disk) + bytes(16)


def test_numbered(tmp_path: Path) -> None:
    one, two, four = _touch(tmp_path, "a.7z.001", "a.7z.002", "a.7z.004")
    _touch(tmp_path, "a.zip.001", "b.7z.001", "a.001")
    assert volumes.members(two) == [one, two, four]
    assert split.whole_set(one) == [one, two]
    assert volumes.first(two) == one
    assert volumes.missing_for(one, reported=False) == "a.7z.003"


def test_numbered_without_the_first(tmp_path: Path) -> None:
    (two,) = _touch(tmp_path, "a.zip.002")
    assert volumes.first(two) == two
    assert volumes.missing_for(two, reported=False) == "a.zip.001"


def test_split_zip(tmp_path: Path) -> None:
    one, two, stray = _touch(tmp_path, "a.z01", "a.z02", "a.z05")
    last = tmp_path / "a.zip"
    last.write_bytes(_end_record(2))
    assert volumes.first(one) == last
    assert volumes.members(last) == [one, two, stray, last]
    assert split.whole_set(last) == [one, two, last]
    assert volumes.missing_for(last, reported=False) == ""
    two.unlink()
    assert volumes.missing_for(last, reported=False) == "a.z02"


def test_a_stray_z01_beside_a_whole_zip(tmp_path: Path) -> None:
    (one,) = _touch(tmp_path, "a.z01")
    last = tmp_path / "a.zip"
    last.write_bytes(_end_record(0))
    assert volumes.first(one) == one
    assert volumes.members(last) == [last]
    assert not split.is_split(last)


def test_one_job_per_selected_set() -> None:
    names = ["a.7z.002", "a.7z.001", "b.z01", "b.zip", "c.zip"]
    chosen = one_per_set([Path("/x", name) for name in names])
    assert [path.name for path in chosen] == ["a.7z.001", "b.zip", "c.zip"]
