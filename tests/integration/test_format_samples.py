"""CAB, LZH and DEB, read by the real libarchive.

No program that writes CAB or LZH is among the tools here, so the samples are built byte by
byte from the published layouts: stored CAB (MS-CAB, ``typeCompress`` 0) and ``-lh0-``
(header level 0). That proves the containers only; MSZIP, LZX and ``-lh5-`` are not tried.
A DEB is an ``ar`` archive, written here by hand and once by GNU ``ar``. Day 41 shows its
outer members and does not look inside ``data.tar.*`` (ADR 0011).
"""

import io
import shutil
import struct
import subprocess
import tarfile
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtWidgets import QFormLayout, QLabel

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar.backend import RarBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core.find import FindOptions, Hit, find
from day41.core.models import ArchiveListing
from day41.core.operations import ExtractOptions, JobControl, Overwrite, Progress, Report
from day41.core.tree import ArchiveTree
from day41.ui.info import ArchiveInfoDialog

SEVEN = shutil.which("7z") or shutil.which("7zz")
AR = shutil.which("ar")

Files = list[tuple[str, bytes]]
# 2026-01-01 00:00:00 as the date and time words of DOS.
DOS_DATE, DOS_TIME = (46 << 9) | (1 << 5) | 1, 0


def cab(files: Files) -> bytes:
    """One folder and one stored data block. Checksum 0 means "none"."""
    entries, body = b"", b""
    for name, data in files:
        raw = name.encode()
        attributes = 0x20 | (0 if raw.isascii() else 0x80)  # 0x80: the name is UTF-8
        entries += struct.pack("<IIHHHH", len(data), len(body), 0, DOS_DATE, DOS_TIME, attributes)
        entries += raw + b"\0"
        body += data
    first_file = 36 + 8  # CFHEADER and CFFOLDER
    first_data = first_file + len(entries)
    block = struct.pack("<IHH", 0, len(body), len(body)) + body
    header = struct.pack(
        "<4sIIIIIBBHHHHH",
        *(b"MSCF", 0, first_data + len(block), 0, first_file, 0),
        *(3, 1, 1, len(files), 0, 0, 0),
    )
    return header + struct.pack("<IHH", first_data, 1, 0) + entries + block


def crc16(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def lzh(files: Files) -> bytes:
    out = b""
    for name, data in files:
        raw = name.encode()
        header = b"-lh0-" + struct.pack(
            "<IIHHBBB", len(data), len(data), DOS_TIME, DOS_DATE, 0x20, 0, len(raw)
        )
        header += raw + struct.pack("<H", crc16(data))
        out += bytes([len(header), sum(header) & 0xFF]) + header + data
    return out + b"\0"


def ar(files: Files) -> bytes:
    """Names padded with spaces, as dpkg writes them. A name here may hold a slash."""
    out = b"!<arch>\n"
    for name, data in files:
        raw = name.encode()
        assert len(raw) <= 16
        out += raw.ljust(16) + f"{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n".encode()
        out += data + b"\n" * (len(data) % 2)
    return out


def tar(compression: str, name: str, data: bytes) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=f"w:{compression}") as made:  # type: ignore[call-overload]
        info = tarfile.TarInfo(name)
        info.size = len(data)
        made.addfile(info, io.BytesIO(data))
    return out.getvalue()


def deb_members(control: str, data: str) -> Files:
    return [
        ("debian-binary", b"2.0\n"),
        (f"control.tar.{control}", tar(control, "./control", b"Package: prov\n")),
        (f"data.tar.{data}", tar(data, "./usr/share/doc/prov/inuti.txt", b"inuti\n")),
    ]


# With folders, where the format has them, and letters outside ASCII.
NESTED: Files = [
    ("mapp å/sub/räka.txt", "räkor\n".encode()),
    ("mapp å/b.bin", bytes(range(256)) * 20),
    ("överst.txt", b"hej"),
]
FLAT: Files = [*deb_members("gz", "xz"), ("_räka", b"abc")]
FLAT_OTHER: Files = [*deb_members("xz", "gz"), ("_räka", b"abc")]


def backslashes(files: Files) -> Files:
    """Both formats store folders the way DOS wrote them."""
    return [(name.replace("/", "\\"), data) for name, data in files]


SAMPLES = [
    pytest.param("cab", lambda: cab(backslashes(NESTED)), NESTED, "CAB", 2, id="cab"),
    pytest.param("lzh", lambda: lzh(backslashes(NESTED)), NESTED, "LHA", 2, id="lzh"),
    pytest.param("deb", lambda: ar(FLAT), FLAT, "AR", 0, id="deb-gz-xz"),
    pytest.param("deb", lambda: ar(FLAT_OTHER), FLAT_OTHER, "AR", 0, id="deb-xz-gz"),
]


def quiet(_: Progress) -> None:
    pass


@pytest.fixture
def backend() -> Backends:
    return Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())


def unpack(backend: Backends, archive: Path, to: Path, **options: object) -> Report:
    return backend.extract(
        ExtractOptions(archive, to, overwrite=Overwrite.REPLACE, **options),  # type: ignore[arg-type]
        quiet,
        JobControl(),
        lambda _: None,
    )


def search(backend: Backends, archive: Path, names: str, spare: Path) -> list[str]:
    hits: list[Hit] = []

    def folder() -> Path:
        spare.mkdir()
        return spare

    options = FindOptions(archive, names=names)
    find(options, backend, folder, hits.append, lambda _: None, threading.Event())
    return sorted(hit.inner for hit in hits)


def info(qtbot, listing: ArchiveListing) -> dict[str, str]:  # type: ignore[no-untyped-def]
    dialog = ArchiveInfoDialog(listing, ArchiveTree(listing.entries))
    qtbot.addWidget(dialog)
    form = dialog.layout()
    assert isinstance(form, QFormLayout)
    shown = {}
    for row in range(form.rowCount()):
        label = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
        if label and field:
            name, value = label.widget(), field.widget()
            assert isinstance(name, QLabel)
            assert isinstance(value, QLabel)
            shown[name.text().rstrip(":")] = value.text()
    return shown


@pytest.mark.parametrize(("suffix", "build", "files", "shown", "folders"), SAMPLES)
def test_a_sample(  # type: ignore[no-untyped-def]
    qtbot,
    backend: Backends,
    tmp_path: Path,
    suffix: str,
    build: Callable[[], bytes],
    files: Files,
    shown: str,
    folders: int,
) -> None:
    archive = tmp_path / f"prov.{suffix}"
    archive.write_bytes(build())
    assert backend.can_open(archive)

    listing = backend.list_archive(archive)
    assert (listing.format_name, listing.warnings) == (shown, [])
    assert [(e.path, e.size) for e in listing.entries] == [(n, len(d)) for n, d in files]

    result = unpack(backend, archive, tmp_path / "ut")
    assert result.ok, result.problems
    out = tmp_path / "ut"
    found = {p.relative_to(out).as_posix(): p for p in out.rglob("*") if p.is_file()}
    assert {name: path.read_bytes() for name, path in found.items()} == dict(files)

    name, data = files[-1] if suffix == "deb" else files[0]
    assert unpack(backend, archive, tmp_path / "en", entries=[name]).ok
    assert [p for p in (tmp_path / "en").rglob("*") if p.is_file()] == [tmp_path / "en" / name]
    assert (tmp_path / "en" / name).read_bytes() == data

    assert search(backend, archive, "räka", tmp_path / "spare") == [name]
    # What is packed inside the inner tars of a DEB is not looked into.
    assert search(backend, archive, "inuti", tmp_path / "spare") == []

    facts = info(qtbot, listing)
    assert (facts["Format"], facts["Files"], facts["Folders"]) == (
        shown,
        str(len(files)),
        str(folders),
    )


@pytest.mark.skipif(SEVEN is None, reason="7z is not installed")
@pytest.mark.parametrize(("suffix", "build", "files", "shown", "folders"), SAMPLES)
def test_another_reader_accepts_the_sample(
    tmp_path: Path,
    suffix: str,
    build: Callable[[], bytes],
    files: Files,
    shown: str,
    folders: int,
) -> None:
    """So that the samples are not only libarchive agreeing with our reading of the layout."""
    archive = tmp_path / f"prov.{suffix}"
    archive.write_bytes(build())
    done = subprocess.run([SEVEN, "t", archive], capture_output=True)  # type: ignore[list-item]
    assert done.returncode == 0, done.stdout


@pytest.mark.skipif(AR is None, reason="ar (binutils) is not installed")
def test_a_deb_written_by_gnu_ar(backend: Backends, tmp_path: Path) -> None:
    files = [*deb_members("xz", "xz"), ("ett långt namn på en fil.txt", b"abc")]
    for name, data in files:
        (tmp_path / name).write_bytes(data)
    archive = tmp_path / "prov.deb"
    subprocess.run([AR, "rc", archive, *(n for n, _ in files)], cwd=tmp_path, check=True)  # type: ignore[list-item]
    listing = backend.list_archive(archive)
    assert (listing.format_name, listing.warnings) == ("AR", [])
    assert [(e.path, e.size) for e in listing.entries] == [(n, len(d)) for n, d in files]
    assert unpack(backend, archive, tmp_path / "ut").ok
    assert {p.name: p.read_bytes() for p in (tmp_path / "ut").iterdir()} == dict(files)


def hostile(suffix: str, outside: Path) -> bytes:
    if suffix == "deb":
        # The name field has 16 bytes: room for "..", not for the path of ``outside``.
        names = ["../upp.txt", "/etc/abs.txt", "a/../../in.txt", "ny\nrad", "ok.txt"]
        return ar([(name, b"x") for name in names])
    names = ["..\\upp.txt", "../upp2.txt", f"{outside}/abs.txt", "a\\..\\..\\in.txt", "ny\nrad"]
    build = cab if suffix == "cab" else lzh
    return build([(name, b"x") for name in [*names, "ok.txt"]])


@pytest.mark.parametrize("suffix", ["cab", "lzh", "deb"])
def test_nothing_leaves_the_destination(backend: Backends, tmp_path: Path, suffix: str) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("hemligt")
    archive = tmp_path / f"ond.{suffix}"
    archive.write_bytes(hostile(suffix, outside))
    listed = [e.path for e in backend.list_archive(archive).entries]
    assert "ny\nrad" in listed
    assert "../upp.txt" in listed  # shown as stored, never resolved
    result = unpack(backend, archive, tmp_path / "ut" / "mapp")
    assert result.ok, result.problems
    assert [p.name for p in outside.iterdir()] == ["secret"]
    assert [p.name for p in (tmp_path / "ut").iterdir()] == ["mapp"]
    out = tmp_path / "ut" / "mapp"
    assert (out / "ok.txt").read_bytes() == b"x"
    assert (out / "ny\nrad").read_bytes() == b"x"
    assert (out / "upp.txt").read_bytes() == b"x"  # put inside, without the ".."
    assert (out / "in.txt").read_bytes() == b"x"
    for path in out.rglob("*"):
        assert path.is_dir() or path.is_file()
        assert not path.is_symlink()
