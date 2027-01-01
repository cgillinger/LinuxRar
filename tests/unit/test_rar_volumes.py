"""Which files make up the archive that is deleted after extracting."""

from pathlib import Path

import pytest

from day41.backends.rar.extract import _volumes


def _rar4(flags: int) -> bytes:
    """The start of a RAR4 archive, built by hand: rar 7 can no longer write this format.

    Signature, then the main header: CRC, type 0x73, flags, size.
    """
    return b"Rar!\x1a\x07\x00" + b"\0\0" + b"\x73" + flags.to_bytes(2, "little") + b"\x0d\0"


def test_volumes(tmp_path: Path) -> None:
    for name in ("x.r00", "x.R01", "X.r02", "x.r00.bak", "y.part2.rar"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "x.rar").write_bytes(_rar4(0x0001))
    (tmp_path / "x.r03").mkdir()
    found = [path.name for path in _volumes(tmp_path / "x.rar")]
    assert found == ["x.rar", "x.R01", "x.r00"]
    assert _volumes(tmp_path / "y.part2.rar") == []


@pytest.mark.parametrize(
    "head",
    [
        _rar4(0),  # not a volume
        b"Rar!\x1a\x07\x01\x00" + _rar4(0x0001)[8:],  # RAR5
        _rar4(0x0001)[:12],  # cut short
        b"",
    ],
)
def test_stale_files_are_left(tmp_path: Path, head: bytes) -> None:
    (tmp_path / "z.rar").write_bytes(head)
    (tmp_path / "z.r00").write_bytes(b"")
    assert _volumes(tmp_path / "z.rar") == [tmp_path / "z.rar"]
