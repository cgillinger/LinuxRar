"""Names in old archives that are not stored as Unicode (ADR 0013)."""

import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.router import Backends
from day41.core.encodings import NAME_ENCODINGS
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import ExtractOptions, JobControl, Overwrite

NAME = "привет.txt"
TEXT = b"hello"


def old_zip(path: Path, raw: bytes) -> Path:
    """A ZIP whose name is ``raw`` without the UTF-8 flag. zipfile would set the flag for
    anything but ASCII, so it writes a placeholder that is then replaced."""
    mark = "#" * len(raw)
    with zipfile.ZipFile(path, "w") as archive:
        # A fixed time: the packed DOS time could otherwise spell out "#" bytes.
        archive.writestr(zipfile.ZipInfo(mark, (2020, 1, 1, 0, 0, 0)), TEXT)
    data = path.read_bytes()
    assert data.count(mark.encode()) == 2  # the local header and the directory
    path.write_bytes(data.replace(mark.encode(), raw))
    return path


def old_rar4(path: Path, raw: bytes, *, volume: bool = False) -> Path:
    """A hand-built RAR 4 with one stored file. No program here can write real ones."""

    def block(kind: int, flags: int, body: bytes) -> bytes:
        header = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(header) & 0xFFFF) + header

    sizes = struct.pack("<IIBIIBBHI", len(TEXT), len(TEXT), 3, zlib.crc32(TEXT), 0x5A210000,
                        29, 0x30, len(raw), 0o100644)  # fmt: skip
    path.write_bytes(
        b"Rar!\x1a\x07\x00"
        + block(0x73, 1 if volume else 0, bytes(6))
        + block(0x74, 0x8000, sizes + raw)
        + TEXT
        + block(0x7B, 0x4000, b"")
    )
    return path


class NoRar:
    """Stands for the rar backend, which must not be asked about names it cannot decode."""

    def __init__(self, opens: bool = False) -> None:
        self.opens = opens
        self.asked: list[str] = []

    def can_open(self, archive: Path) -> bool:
        return self.opens

    def list_archive(self, archive: Path, password: str | None = None, **_: str):  # type: ignore[no-untyped-def]
        self.asked.append("list")
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "rar was asked")

    def extract(self, *_: object):  # type: ignore[no-untyped-def]
        self.asked.append("extract")
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "rar was asked")


def extract(backend, archive: Path, destination: Path, **more: str) -> list[str]:  # type: ignore[no-untyped-def]
    destination.mkdir()
    options = ExtractOptions(archive, destination, overwrite=Overwrite.REPLACE, **more)
    report = backend.extract(options, lambda _: None, JobControl(), lambda _: None)
    assert not report.problems
    return sorted(p.name for p in destination.iterdir())


def test_the_chosen_code_page_reads_a_zip(tmp_path: Path) -> None:
    archive = old_zip(tmp_path / "old.zip", NAME.encode("cp866"))
    assert NAME.encode("cp866") in archive.read_bytes()
    backend = LibarchiveBackend()

    stored = backend.list_archive(archive)
    assert stored.entries[0].path == NAME.encode("cp866").decode("cp437")
    assert stored.names_not_utf8 and stored.name_encoding == "" and not stored.warnings

    chosen = backend.list_archive(archive, name_encoding="CP866")
    assert [e.path for e in chosen.entries] == [NAME]
    assert chosen.name_encoding == "CP866" and not chosen.names_not_utf8
    assert chosen.entries[0].crc == f"{zlib.crc32(TEXT):08X}"
    assert chosen.entries[0].packed_size == len(TEXT)

    assert extract(backend, archive, tmp_path / "out", name_encoding="CP866") == [NAME]
    assert (tmp_path / "out" / NAME).read_bytes() == TEXT


@pytest.mark.parametrize("encoding", NAME_ENCODINGS)
def test_a_utf8_zip_is_the_same_in_every_code_page(tmp_path: Path, encoding: str) -> None:
    with zipfile.ZipFile(tmp_path / "new.zip", "w") as archive:
        archive.writestr(NAME, TEXT)  # zipfile sets the UTF-8 flag
    listing = LibarchiveBackend().list_archive(tmp_path / "new.zip", name_encoding=encoding)
    assert [e.path for e in listing.entries] == [NAME]
    assert not listing.names_not_utf8


def test_a_name_that_does_not_fit_the_code_page_is_an_error(tmp_path: Path) -> None:
    archive = old_zip(tmp_path / "old.zip", NAME.encode("cp866"))
    backend = LibarchiveBackend()
    with pytest.raises(ArchiveError) as listed:
        backend.list_archive(archive, name_encoding="SHIFT_JIS")
    assert listed.value.kind is ErrorKind.ENCODING
    with pytest.raises(ArchiveError) as extracted:
        extract(backend, archive, tmp_path / "out", name_encoding="SHIFT_JIS")
    assert extracted.value.kind is ErrorKind.ENCODING
    assert not list((tmp_path / "out").iterdir())


def test_only_listed_code_pages_reach_libarchive(tmp_path: Path) -> None:
    archive = old_zip(tmp_path / "old.zip", b"a")
    with pytest.raises(ArchiveError) as error:
        LibarchiveBackend().list_archive(archive, name_encoding="CP866,zip:ignorecrc32")
    assert error.value.kind is ErrorKind.USAGE


def test_chosen_entries_are_extracted_under_their_read_names(tmp_path: Path) -> None:
    archive = old_zip(tmp_path / "old.zip", NAME.encode("cp866"))
    backends = Backends(NoRar(), LibarchiveBackend())
    (tmp_path / "out").mkdir()
    options = ExtractOptions(
        archive, tmp_path / "out", [NAME], Overwrite.REPLACE, name_encoding="CP866"
    )
    backends.extract(options, lambda _: None, JobControl(), lambda _: None)
    assert (tmp_path / "out" / NAME).read_bytes() == TEXT


def test_rar4_goes_to_libarchive_when_a_code_page_is_chosen(tmp_path: Path) -> None:
    archive = old_rar4(tmp_path / "old.rar", NAME.encode("cp866"))
    rar = NoRar(opens=True)
    backends = Backends(rar, LibarchiveBackend())
    with pytest.raises(ArchiveError, match="rar was asked"):
        backends.list_archive(archive)

    listing = backends.list_archive(archive, name_encoding="CP866")
    assert [e.path for e in listing.entries] == [NAME]
    assert listing.format_name == "RAR4"
    assert extract(backends, archive, tmp_path / "out", name_encoding="CP866") == [NAME]
    assert (tmp_path / "out" / NAME).read_bytes() == TEXT
    assert rar.asked == ["list"]


def test_rar5_stays_with_rar_and_a_rar4_volume_set_is_refused(tmp_path: Path) -> None:
    (tmp_path / "new.rar").write_bytes(b"Rar!\x1a\x07\x01\x00" + bytes(20))
    volume = old_rar4(tmp_path / "set.part1.rar", b"a", volume=True)
    rar = NoRar(opens=True)
    backends = Backends(rar, LibarchiveBackend())
    with pytest.raises(ArchiveError, match="rar was asked"):
        backends.list_archive(tmp_path / "new.rar", name_encoding="CP866")
    with pytest.raises(ArchiveError) as error:
        backends.list_archive(volume, name_encoding="CP866")
    assert error.value.kind is ErrorKind.ENCODING
    assert rar.asked == ["list"]
