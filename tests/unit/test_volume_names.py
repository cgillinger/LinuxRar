from pathlib import Path

import pytest

from day41.core import volumes

RAR5 = b"Rar!\x1a\x07\x01\x00"


def touch(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).write_bytes(b"x")


def header(flags: int) -> bytes:
    """A RAR5 main header: CRC, size, type 1, header flags 0, archive flags."""
    return RAR5 + b"\0\0\0\0" + bytes([3, 1, 0, flags])


@pytest.mark.parametrize(
    "given,names",
    [
        ("x.part3.rar", ["x.part1.rar", "x.part2.rar", "x.part3.rar"]),
        ("x.part03.rar", ["x.part01.rar", "x.part02.rar", "x.part03.rar"]),
        ("X.R01", ["X.RAR", "X.R00", "X.R01"]),
        ("a.b.r00", ["a.b.rar", "a.b.r00"]),
    ],
)
def test_first_and_absent(tmp_path: Path, given: str, names: list[str]) -> None:
    path = tmp_path / given
    touch(tmp_path, given)
    assert volumes.first(path) == path  # the first one is not there
    assert volumes.first_absent(path) == tmp_path / names[0]
    touch(tmp_path, *names)
    assert volumes.first(path) == tmp_path / names[0]
    absent = volumes.first_absent(path)
    assert absent is not None and not absent.exists()
    assert volumes.members(path) == sorted(tmp_path / name for name in names)


def test_missing_for(tmp_path: Path) -> None:
    touch(tmp_path, "x.part1.rar", "x.part3.rar")
    assert volumes.missing_for(tmp_path / "x.part3.rar", reported=False) == "x.part2.rar"
    # Nobody knows where a set ends: only the engine can say that more should follow.
    assert volumes.missing_for(tmp_path / "x.part1.rar", reported=False) == ""
    assert volumes.missing_for(tmp_path / "x.part1.rar", reported=True) == "x.part2.rar"
    assert volumes.missing_for(tmp_path / "plain.zip", reported=True) == ""


def test_plain_archive_is_not_grouped(tmp_path: Path) -> None:
    (tmp_path / "x.rar").write_bytes(header(0))
    touch(tmp_path, "x.r00")  # left from something else
    assert volumes.members(tmp_path / "x.rar") == [tmp_path / "x.rar"]
    assert volumes.first(tmp_path / "x.r00") == tmp_path / "x.r00"
    assert volumes.missing_for(tmp_path / "x.rar", reported=True) == ""


@pytest.mark.parametrize(
    "data,expected",
    [
        (header(1), True),
        (header(0), False),
        (RAR5 + b"\0\0\0\0\x03\x04\x00\x00", None),  # encrypted headers
        (b"Rar!\x1a\x07\x00\0\0\x73\x01\x00\x0d\x00", True),
        (RAR5, None),
        (b"nothing", None),
    ],
)
def test_is_volume(tmp_path: Path, data: bytes, expected: bool | None) -> None:
    (tmp_path / "a").write_bytes(data)
    assert volumes.is_volume(tmp_path / "a") is expected
