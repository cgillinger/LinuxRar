"""Reading small packed files in this process."""

import bz2
import gzip
import importlib
import io
import lzma
import tarfile
from pathlib import Path

import pytest

from day41.core import quickread

_PACK = {".gz": gzip.compress, ".bz2": bz2.compress, ".xz": lzma.compress}
try:
    _PACK[".zst"] = importlib.import_module("compression.zstd").compress
except ImportError:
    pass


def read(path: Path) -> bytes:
    return b"".join(quickread.chunks(str(path)))


@pytest.mark.parametrize("suffix", _PACK)
def test_each_format_also_in_parts(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"log{suffix}"
    path.write_bytes(_PACK[suffix](b"first ") + _PACK[suffix](b"second"))
    assert read(path) == b"first second"
    assert quickread.inner_name(path.name) == "log"


@pytest.mark.parametrize("suffix", _PACK)
def test_truncated_is_not_read(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"log{suffix}"
    path.write_bytes(_PACK[suffix](b"needle " * 1000)[:-5])
    with pytest.raises(Exception):  # noqa: B017, each module has its own
        read(path)


def test_the_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quickread, "UNPACKED_LIMIT", 3 * quickread._CHUNK)
    path = tmp_path / "bomb.gz"
    path.write_bytes(gzip.compress(b"a" * 10 * quickread._CHUNK))
    got = 0
    with pytest.raises(quickread.NotQuick, match="too large"):
        for chunk in quickread.chunks(str(path)):
            got += len(chunk)
    assert got == quickread.UNPACKED_LIMIT
    monkeypatch.setattr(quickread, "PACKED_LIMIT", 10)
    with pytest.raises(quickread.NotQuick, match="small"):
        read(path)


@pytest.mark.parametrize("data", [b"plain text", b"PK\x03\x04", bz2.compress(b"x")])
def test_not_what_the_name_says(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "log.gz"
    path.write_bytes(data)
    with pytest.raises(quickread.NotQuick):
        read(path)


def _tar() -> bytes:
    made = io.BytesIO()
    with tarfile.open(fileobj=made, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        tar.addfile(tarfile.TarInfo("a"))
    return made.getvalue()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        _tar(),
        bytes(1024),
        b"PK\x05\x06" + bytes(18),
        b"070701" + b"0" * 104,
        b"!<arch>\n",
        b"MSCF\0\0\0\0",
        b"\x20\x00-lh5-",
        bytes(32768) + b"\x01CD001",
    ],
    ids=["empty", "tar", "zeros", "zip", "cpio", "ar", "cab", "lha", "iso"],
)
def test_archives_inside_are_left_to_the_worker(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "a.gz"
    path.write_bytes(gzip.compress(data))
    with pytest.raises(quickread.NotQuick):
        read(path)


@pytest.mark.parametrize("name", [".gz", "..gz", "a.tar", "a.lz4", "a.zip"])
def test_names_left_to_the_worker(name: str) -> None:
    assert quickread.inner_name(name) is None


def test_xz_has_a_memory_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A header can ask liblzma for gigabytes; over the limit the worker takes it."""
    path = tmp_path / "log.xz"
    path.write_bytes(lzma.compress(b"needle " * 1000))
    assert read(path) == b"needle " * 1000
    monkeypatch.setattr(quickread, "XZ_MEMLIMIT", 64 * 1024)
    with pytest.raises(lzma.LZMAError):
        read(path)
