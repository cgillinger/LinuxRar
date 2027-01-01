"""ZIP, TAR, 7z and the others, with the real libarchive and 7z."""

import gzip
import io
import os
import shutil
import stat
import struct
import subprocess
import tarfile
import time
import zipfile
from pathlib import Path

import pytest

from day41.backends.base import Capability
from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar.backend import RarBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.backends.shared.stage import UNPACK_RESERVE, unpack_limit
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    ExtractOptions,
    JobControl,
    Overwrite,
    PathMode,
    Progress,
    UpdateMode,
)

SEVEN = shutil.which("7z") or shutil.which("7zz")
needs_7z = pytest.mark.skipif(SEVEN is None, reason="7z is not installed")
STAMP = 1_580_700_306_123_456_789
CREATED = [
    "zip",
    "tar",
    "tar.gz",
    "tar.bz2",
    "tar.xz",
    "tar.zst",
    pytest.param("7z", marks=needs_7z),
]


def quiet(_: Progress) -> None:
    pass


@pytest.fixture
def backend() -> Backends:
    return Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    top = tmp_path / "in" / "mapp å"
    (top / "sub" / "tom").mkdir(parents=True)
    (top / "ä ö.txt").write_text("hej\n" * 1000)
    (top / "sub" / "b.bin").write_bytes(os.urandom(300_000))
    (top / "sub" / "run").write_text("#!/bin/sh\n")
    (top / "sub" / "run").chmod(0o750)
    (top / "link").symlink_to("sub/run")
    (top / "star*?.txt").write_text("*")
    (top / "@list").write_text("@")
    (top / "-dash").write_text("-")
    os.utime(top / "ä ö.txt", ns=(STAMP, STAMP))
    return top


def make(backend: Backends, archive: Path, *sources: Path, **options: object):  # type: ignore[no-untyped-def]
    wanted = CreateOptions(archive, list(sources), **options)  # type: ignore[arg-type]
    return backend.create(wanted, quiet, JobControl())


def unpack(backend: Backends, archive: Path, to: Path, **options: object):  # type: ignore[no-untyped-def]
    options.setdefault("overwrite", Overwrite.REPLACE)
    wanted = ExtractOptions(archive, to, **options)  # type: ignore[arg-type]
    return backend.extract(wanted, quiet, JobControl(), lambda _: None)


def names(backend: Backends, archive: Path, password: str | None = None) -> list[str]:
    return sorted(e.path for e in backend.list_archive(archive, password).entries)


def picture(folder: Path) -> dict[str, object]:
    found: dict[str, object] = {}
    for path in folder.rglob("*"):
        key = str(path.relative_to(folder))
        if path.is_symlink():
            found[key] = "-> " + os.readlink(path)
        elif path.is_dir():
            found[key] = None
        else:
            found[key] = (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
    return found


@pytest.mark.parametrize("suffix", CREATED)
def test_round_trip(backend: Backends, tree: Path, tmp_path: Path, suffix: str) -> None:
    archive = tmp_path / f"ut.{suffix}"
    assert make(backend, archive, tree, test_after=True).ok
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".day41")] == []
    listing = backend.list_archive(archive)
    assert listing.format_name == suffix.upper().replace("7Z", "7z")
    assert not listing.warnings
    entry = next(e for e in listing.entries if e.path == "mapp å/ä ö.txt")
    assert (entry.size, (entry.mtime_ns or 0) // 10**9) == (4000, STAMP // 10**9)
    assert next(e for e in listing.entries if e.path.endswith("link")).link_target
    result = unpack(backend, archive, tmp_path / "ut")
    assert result.ok, result.problems
    assert picture(tmp_path / "ut") == picture(tree.parent)
    assert (tmp_path / "ut/mapp å/ä ö.txt").stat().st_mtime_ns // 10**9 == STAMP // 10**9
    tested = backend.test(archive, None, quiet, JobControl())
    assert tested.ok
    assert tested.files_done >= 6


@pytest.mark.parametrize("suffix", CREATED)
def test_some_files_only(backend: Backends, tree: Path, tmp_path: Path, suffix: str) -> None:
    archive = tmp_path / f"ut.{suffix}"
    make(backend, archive, tree)
    chosen = ["mapp å/star*?.txt", "mapp å/@list", "mapp å/sub"]
    result = unpack(
        backend,
        archive,
        tmp_path / "ut",
        entries=chosen,
        base="mapp å",
        path_mode=PathMode.RELATIVE,
    )
    assert result.ok, result.problems
    assert set(picture(tmp_path / "ut")) == {
        "star*?.txt",
        "@list",
        "sub",
        "sub/b.bin",
        "sub/run",
        "sub/tom",
    }


@pytest.mark.parametrize("suffix", ["zip", pytest.param("7z", marks=needs_7z)])
def test_passwords(backend: Backends, tree: Path, tmp_path: Path, suffix: str) -> None:
    archive = tmp_path / f"ut.{suffix}"
    make(backend, archive, tree, password="häst batteri", test_after=True)
    assert any(e.encrypted for e in backend.list_archive(archive).entries)
    for password, kind in ((None, ErrorKind.PASSWORD_REQUIRED), ("fel", ErrorKind.WRONG_PASSWORD)):
        for job in (
            lambda p=password: unpack(backend, archive, tmp_path / "ut", password=p),
            lambda p=password: backend.test(archive, p, quiet, JobControl()),
        ):
            with pytest.raises(ArchiveError) as caught:
                job()
            assert caught.value.kind is kind
            assert "fel" not in caught.value.detail.split()
    assert not any(p.is_file() for p in (tmp_path / "ut").rglob("*"))
    assert unpack(backend, archive, tmp_path / "ut", password="häst batteri").ok
    assert picture(tmp_path / "ut") == picture(tree.parent)


@needs_7z
def test_7z_with_hidden_names(backend: Backends, tree: Path, tmp_path: Path) -> None:
    archive = tmp_path / "ut.7z"
    make(backend, archive, tree, password="hemligt", encrypt_names=True, solid=True)
    with pytest.raises(ArchiveError) as caught:
        backend.list_archive(archive)
    assert caught.value.kind is ErrorKind.PASSWORD_REQUIRED
    with pytest.raises(ArchiveError) as caught:
        backend.list_archive(archive, "fel")
    assert caught.value.kind is ErrorKind.WRONG_PASSWORD
    assert "mapp å/link" in names(backend, archive, "hemligt")


@needs_7z
def test_our_encrypted_zip_opens_elsewhere(backend: Backends, tree: Path, tmp_path: Path) -> None:
    archive = tmp_path / "ut.zip"
    make(backend, archive, tree, password="hemligt")
    done = subprocess.run([SEVEN, "t", archive], input=b"hemligt\n", capture_output=True)  # type: ignore[list-item]
    assert done.returncode == 0


def test_no_password_where_there_is_no_encryption(
    backend: Backends, tree: Path, tmp_path: Path
) -> None:
    with pytest.raises(ArchiveError):
        make(backend, tmp_path / "ut.tar.gz", tree, password="hemligt")
    assert not (tmp_path / "ut.tar.gz").exists()


@pytest.mark.parametrize("suffix", CREATED)
def test_filters(backend: Backends, tree: Path, tmp_path: Path, suffix: str) -> None:
    archive = tmp_path / f"ut.{suffix}"
    make(backend, archive, tree, exclude=["*.bin", "tom"])
    found = names(backend, archive)
    assert "mapp å/sub/run" in found
    assert not [n for n in found if n.endswith((".bin", "tom"))]


# Changing a ZIP


@pytest.fixture
def archive(backend: Backends, tree: Path, tmp_path: Path) -> Path:
    path = tmp_path / "a.zip"
    make(backend, path, tree, comment="först å")
    return path


def test_delete_rename_and_comment(backend: Backends, archive: Path, tmp_path: Path) -> None:
    control = JobControl()
    before = zipfile.ZipFile(archive).infolist()
    assert backend.list_archive(archive).comment == "först å"
    backend.delete(archive, ["mapp å/sub/b.bin", "mapp å/star*?.txt"], None, quiet, control)
    backend.rename(archive, "mapp å/sub", "mapp å/ny ö", None, quiet, control)
    backend.set_comment(archive, "sedan", None, quiet, control)
    assert names(backend, archive) == [
        "mapp å",
        "mapp å/-dash",
        "mapp å/@list",
        "mapp å/link",
        "mapp å/ny ö",
        "mapp å/ny ö/run",
        "mapp å/ny ö/tom",
        "mapp å/ä ö.txt",
    ]
    assert backend.list_archive(archive).comment == "sedan"
    with zipfile.ZipFile(archive) as changed:
        assert changed.testzip() is None
        assert len(changed.infolist()) == len(before) - 2
    if shutil.which("unzip"):
        assert subprocess.run(["unzip", "-tqq", archive]).returncode == 0
    if SEVEN:
        assert subprocess.run([SEVEN, "t", archive], capture_output=True).returncode == 0
    assert unpack(backend, archive, tmp_path / "ut").ok
    assert os.access(tmp_path / "ut/mapp å/ny ö/run", os.X_OK)


def test_refused_changes_leave_the_archive(backend: Backends, archive: Path) -> None:
    before = archive.read_bytes()
    for job in (
        lambda: backend.delete(archive, ["mapp å"], None, quiet, JobControl()),
        lambda: backend.delete(archive, ["finns inte"], None, quiet, JobControl()),
        lambda: backend.rename(archive, "mapp å/link", "mapp å/sub", None, quiet, JobControl()),
        lambda: backend.rename(archive, "mapp å/link", "../ut", None, quiet, JobControl()),
        lambda: backend.lock(archive, None, quiet, JobControl()),
    ):
        with pytest.raises(ArchiveError):
            job()
    assert archive.read_bytes() == before


def test_add_to_a_zip(backend: Backends, archive: Path, tree: Path, tmp_path: Path) -> None:
    (tree / "ä ö.txt").write_text("nytt")
    (tree / "extra").write_text("extra")
    make(backend, archive, tree, password="hemligt")
    entries = {e.path: e for e in backend.list_archive(archive).entries}
    assert entries["mapp å/ä ö.txt"].size == 4
    assert entries["mapp å/extra"].encrypted
    assert len(entries) == len(backend.list_archive(archive).entries)
    make(backend, archive, tree / "extra", into="mapp å/sub")
    assert "mapp å/sub/extra" in names(backend, archive)
    assert backend.list_archive(archive).comment == "först å"


def test_update_modes(backend: Backends, archive: Path, tree: Path) -> None:
    (tree / "ny").write_text("ny")
    (tree / "ä ö.txt").write_text("äldre")
    os.utime(tree / "ä ö.txt", ns=(0, 0))
    make(backend, archive, tree, update_mode=UpdateMode.ADD_UPDATE)
    entries = {e.path: e.size for e in backend.list_archive(archive).entries}
    assert entries["mapp å/ä ö.txt"] == 4000  # the archived one is newer
    assert "mapp å/ny" in entries
    (tree / "ny").unlink()
    make(backend, archive, tree, update_mode=UpdateMode.SYNCHRONIZE)
    entries = {e.path: e.size for e in backend.list_archive(archive).entries}
    assert "mapp å/ny" not in entries
    assert entries["mapp å/ä ö.txt"] == 6


def test_add_only_some_of_the_sources(backend: Backends, tmp_path: Path) -> None:
    """The second step of "ask before overwrite", which keeps the names."""
    top = tmp_path / "top"
    (top / "sub").mkdir(parents=True)
    for name in ("a", "sub/b"):
        (top / name).write_text("old")
    archive = tmp_path / "some.zip"
    make(backend, archive, top)
    for name in ("a", "sub/b"):
        (top / name).write_text("newer")
    make(backend, archive, top, members=[str(top / "sub" / "b")])
    sizes = {e.path: e.size for e in backend.list_archive(archive).entries if not e.is_dir}
    assert sizes == {"top/a": 3, "top/sub/b": 5}


def test_old_encryption_survives_a_change(backend: Backends, tmp_path: Path) -> None:
    if not shutil.which("zip"):
        pytest.skip("zip is not installed")
    (tmp_path / "a").write_text("a" * 100)
    (tmp_path / "b").write_text("b" * 100)
    archive = tmp_path / "old.zip"
    # From a pipe, so that sizes follow the data.
    subprocess.run(["zip", "-q", "-P", "hemligt", archive, "a", "b"], cwd=tmp_path, check=True)
    backend.rename(archive, "a", "c", None, quiet, JobControl())
    assert unpack(backend, archive, tmp_path / "ut", password="hemligt").ok
    assert (tmp_path / "ut/c").read_text() == "a" * 100


def test_a_changed_archive_is_not_overwritten(backend: Backends, tmp_path: Path) -> None:
    archive = tmp_path / "x.tar.gz"
    archive.write_bytes(gzip.compress(b"hej"))
    (tmp_path / "a").write_text("a")
    with pytest.raises(ArchiveError):
        make(backend, archive, tmp_path / "a")
    assert gzip.decompress(archive.read_bytes()) == b"hej"


# Names and hostile archives


def old_zip(path: Path) -> None:
    """As Windows wrote it: names in the DOS code page and no flag to say so."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as made:
        made.writestr("rXksmXrgXs.txt", "hej")
        made.writestr("b.txt", "b")
    path.write_bytes(data.getvalue().replace(b"rXksmXrgXs", "räksmörgås".encode("cp437")))


def test_old_windows_names(backend: Backends, tmp_path: Path) -> None:
    archive = tmp_path / "gammal.zip"
    old_zip(archive)
    assert names(backend, archive) == ["b.txt", "räksmörgås.txt"]
    assert unpack(backend, archive, tmp_path / "ut", entries=["räksmörgås.txt"]).ok
    assert (tmp_path / "ut/räksmörgås.txt").read_text() == "hej"
    backend.delete(archive, ["b.txt"], None, quiet, JobControl())
    backend.rename(archive, "räksmörgås.txt", "ål.txt", None, quiet, JobControl())
    assert names(backend, archive) == ["ål.txt"]


def hostile_zip(path: Path, outside: Path) -> None:
    with zipfile.ZipFile(path, "w") as made:
        made.writestr("../upp.txt", "x")
        made.writestr(f"{outside}/abs.txt", "x")
        link = zipfile.ZipInfo("d")
        link.create_system, link.external_attr = 3, 0o120777 << 16
        made.writestr(link, str(outside))
        made.writestr("d/genom.txt", "x")
        made.writestr("ny\nrad", "x")
        made.writestr("ok.txt", "x")


def hostile_tar(path: Path, outside: Path) -> None:
    with tarfile.open(path, "w:gz") as made:

        def add(
            name: str, kind: bytes = tarfile.REGTYPE, link: str = "", mode: int = 0o644
        ) -> None:
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.mode = kind, link, mode
            info.size = 1 if kind == tarfile.REGTYPE else 0
            made.addfile(info, io.BytesIO(b"x") if info.size else None)

        add("../upp.txt")
        add(f"{outside}/abs.txt")
        add("d", tarfile.SYMTYPE, str(outside))
        add("d/genom.txt")
        add("hard", tarfile.LNKTYPE, str(outside / "secret"))
        add("fifo", tarfile.FIFOTYPE)
        add("suid", mode=0o4755)
        add("ny\nrad")
        add("ok.txt")


@pytest.mark.parametrize("build", [hostile_zip, hostile_tar])
def test_nothing_leaves_the_destination(backend: Backends, tmp_path: Path, build: object) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("hemligt")
    archive = tmp_path / "ond.bin"
    build(archive, outside)  # type: ignore[operator]
    assert "ny\nrad" in names(backend, archive)
    result = unpack(backend, archive, tmp_path / "ut" / "mapp")
    assert not result.ok
    assert result.problems
    assert [p.name for p in outside.iterdir()] == ["secret"]
    assert [p.name for p in (tmp_path / "ut").iterdir()] == ["mapp"]
    out = tmp_path / "ut" / "mapp"
    assert (out / "ok.txt").read_text() == "x"
    assert (out / "ny\nrad").read_text() == "x"
    assert not (out / "d").is_symlink()
    for path in out.rglob("*"):
        assert "hemligt" not in (path.read_text() if path.is_file() else "")
        assert not path.lstat().st_mode & 0o7000
        assert path.is_dir() or path.is_file()


def test_the_worker_is_confined(tmp_path: Path) -> None:
    from day41.backends.libarchive.client import ask, reading
    from day41.process import landlock

    if not landlock.supported():
        pytest.skip("no Landlock")
    secret = tmp_path / "secret.tar"
    with tarfile.open(secret, "w") as made:
        made.addfile(tarfile.TarInfo("x"))
    # Allowed to read another file only: opening this one must fail.
    with pytest.raises(ArchiveError) as caught:
        ask({"do": "list", "archive": str(secret)}, reading(tmp_path / "other"))
    assert caught.value.kind is ErrorKind.READ


# Damage


@pytest.mark.parametrize("suffix", CREATED)
def test_damage_is_found(backend: Backends, tree: Path, tmp_path: Path, suffix: str) -> None:
    archive = tmp_path / f"ut.{suffix}"
    make(backend, archive, tree)
    if suffix == "tar":
        pytest.skip("TAR has no checksums for contents")
    data = bytearray(archive.read_bytes())
    data[len(data) // 2] ^= 0xFF
    archive.write_bytes(data)
    try:
        assert not backend.test(archive, None, quiet, JobControl()).ok
    except ArchiveError as error:
        assert error.kind in (ErrorKind.CHECKSUM, ErrorKind.BAD_ARCHIVE)


def test_a_wrong_gzip_checksum_is_found(backend: Backends, tree: Path, tmp_path: Path) -> None:
    archive = tmp_path / "ut.tar.gz"
    make(backend, archive, tree)
    data = bytearray(archive.read_bytes())
    data[-7] ^= 0xFF
    archive.write_bytes(data)
    assert backend.test(archive, None, quiet, JobControl()).worst is ErrorKind.CHECKSUM
    listing = backend.list_archive(archive)
    assert listing.entries
    assert "damaged" in listing.warnings[0]
    assert listing.damaged


def test_what_came_before_the_damage_is_kept(backend: Backends, tree: Path, tmp_path: Path) -> None:
    archive = tmp_path / "ut.tar"
    make(backend, archive, tree / "ä ö.txt", tree / "sub" / "b.bin")
    archive.write_bytes(archive.read_bytes()[: archive.stat().st_size // 2])
    result = unpack(backend, archive, tmp_path / "ut", delete_archive=True)
    assert not result.ok
    assert result.files_done == 1
    assert not (tmp_path / "ut/sub/b.bin").exists()
    assert archive.exists()


# Other formats, recognition and the rest


def test_a_single_compressed_file(backend: Backends, tmp_path: Path) -> None:
    archive = tmp_path / "brev.txt.gz"
    archive.write_bytes(gzip.compress(b"hej" * 1000))
    listing = backend.list_archive(archive)
    assert [(e.path, e.size) for e in listing.entries] == [("brev.txt", 3000)]
    assert listing.format_name == "GZ"
    assert unpack(backend, archive, tmp_path / "ut").ok
    assert (tmp_path / "ut/brev.txt").read_bytes() == b"hej" * 1000


def test_what_is_an_archive(backend: Backends, tmp_path: Path) -> None:
    def looks(name: str, data: bytes) -> bool:
        path = tmp_path / name
        path.write_bytes(data)
        return backend.can_open(path)

    assert not looks("a.zip", b"hej")
    assert not looks("a.txt", b"\0" * 1000)
    assert not looks("a.lzma", b"\x5d\0")
    assert looks("a.bin", b"PK\x05\x06" + bytes(18))
    assert not backend.can_open(tmp_path)
    assert backend.list_archive(tmp_path / "a.bin").entries == []


@needs_7z
def test_arj_is_read(backend: Backends, tmp_path: Path) -> None:
    def head(kind: int, name: bytes, packed: int, size: int, crc: int) -> bytes:
        body = struct.pack(
            "<BBBBBBBBIIIIHHH", 30, 11, 1, 2, 0, 0, kind, 0, 0, packed, size, crc, 0, 0, 0
        )
        body += name + b"\0\0"
        return b"\x60\xea" + struct.pack("<H", len(body)) + body + struct.pack("<IH", _crc(body), 0)

    archive = tmp_path / "a.arj"
    archive.write_bytes(
        head(2, b"a.arj", 0, 0, 0)
        + head(0, b"x.txt", 3, 3, _crc(b"hej"))
        + b"hej"
        + b"\x60\xea\0\0"
    )
    assert names(backend, archive) == ["x.txt"]
    assert backend.list_archive(archive).format_name == "ARJ"
    assert unpack(backend, archive, tmp_path / "ut").ok
    assert (tmp_path / "ut/x.txt").read_bytes() == b"hej"


def _crc(data: bytes) -> int:
    import zlib

    return zlib.crc32(data)


@needs_7z
@pytest.mark.parametrize("kind", ["7z", "zip"])
def test_volumes(backend: Backends, tree: Path, tmp_path: Path, kind: str) -> None:
    name = tmp_path / f"v.{kind}"
    subprocess.run([SEVEN, "a", f"-t{kind}", "-v100k", name, tree], capture_output=True, check=True)  # type: ignore[list-item]
    first = tmp_path / f"v.{kind}.001"
    listing = backend.list_archive(first)
    assert (listing.volume, listing.warnings) == (True, [])
    assert not backend.abilities(listing.format_name) & Capability.EDIT
    result = unpack(backend, first, tmp_path / "ut", delete_archive=True)
    assert (tmp_path / "ut/mapp å/sub/b.bin").stat().st_size == 300_000
    assert result.ok, result.problems
    assert not list(tmp_path.glob("v.*"))  # the whole set, as for RAR volumes


@needs_7z
def test_a_name_cannot_forge_entries_in_a_7z(backend: Backends, tmp_path: Path) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "a\n\nPath = falsk\nSize = 1").write_text("x")
    (folder / "b\r\n----------").write_text("x")
    subprocess.run(
        [SEVEN, "a", tmp_path / "a.7z", "."], cwd=folder, capture_output=True, check=True
    )  # type: ignore[list-item]
    files = [e for e in backend.list_archive(tmp_path / "a.7z").entries if not e.is_dir]
    assert len(files) == 2
    assert "falsk" not in {e.path for e in files}


@pytest.mark.parametrize("suffix", CREATED)
def test_sources_are_deleted_only_when_safe(
    backend: Backends, tree: Path, tmp_path: Path, suffix: str
) -> None:
    archive = tmp_path / f"ut.{suffix}"
    result = make(backend, archive, tree, after=AfterArchiving.DELETE)
    assert result.ok, result.problems
    assert not tree.exists()
    result = unpack(backend, archive, tmp_path / "ut", delete_archive=True)
    assert result.ok, result.problems
    assert not archive.exists()


def test_cancel_leaves_nothing(backend: Backends, tree: Path, tmp_path: Path) -> None:
    for suffix in ("zip", "tar.xz"):
        control = JobControl()

        def stop(_: Progress, control: JobControl = control) -> None:
            control.stop()

        with pytest.raises(ArchiveError) as caught:
            backend.create(CreateOptions(tmp_path / f"ut.{suffix}", [tree]), stop, control)
        assert caught.value.kind is ErrorKind.CANCELLED
    assert [p.name for p in tmp_path.iterdir()] == ["in"]


def test_abilities_follow_the_format(backend: Backends, tree: Path, tmp_path: Path) -> None:
    for suffix, comment in (("zip", True), ("tar.gz", False)):
        make(backend, tmp_path / f"ut.{suffix}", tree)
        listing = backend.list_archive(tmp_path / f"ut.{suffix}")
        assert backend.abilities(listing.format_name) & Capability.EDIT
        assert bool(backend.abilities(listing.format_name) & Capability.COMMENT) is comment
        assert not backend.abilities(listing.format_name) & Capability.LOCK


def test_a_missing_7z_is_said(tmp_path: Path) -> None:
    alone = SevenZipBackend("/nowhere/7z")
    (tmp_path / "a.7z").write_bytes(b"7z\xbc\xaf\x27\x1c")
    with pytest.raises(ArchiveError) as caught:
        alone.list_archive(tmp_path / "a.7z")
    assert caught.value.kind is ErrorKind.TOOL_MISSING


@pytest.mark.parametrize(
    ("form", "filters", "shown"),
    [
        ("iso9660", "", "ISO"),
        ("xar", "", "XAR"),
        ("cpio_newc", "", "CPIO"),
        ("ustar", "lz4", "TAR.LZ4"),
        ("ustar", "lzip", "TAR.LZ"),
        ("ustar", "compress", "TAR.Z"),
    ],
)
def test_formats_that_are_only_read(
    backend: Backends, tmp_path: Path, form: str, filters: str, shown: str
) -> None:
    import ctypes

    lib, void = ctypes.CDLL("libarchive.so.13"), ctypes.c_void_p
    for name in ("archive_write_new", "archive_entry_new"):
        getattr(lib, name).restype = void
    writer, entry = void(lib.archive_write_new()), void(lib.archive_entry_new())
    if getattr(lib, f"archive_write_set_format_{form}")(writer) != 0:
        pytest.skip(f"this libarchive cannot write {form}")
    if filters:
        assert getattr(lib, f"archive_write_add_filter_{filters}")(writer) == 0
    archive = tmp_path / "a.bin"
    assert lib.archive_write_open_filename(writer, os.fsencode(archive)) == 0
    lib.archive_entry_copy_pathname(entry, b"brev.txt")
    lib.archive_entry_set_mode(entry, 0o100644)
    lib.archive_entry_set_size(entry, ctypes.c_int64(3))
    assert lib.archive_write_header(writer, entry) == 0
    lib.archive_write_data(writer, b"hej", ctypes.c_size_t(3))
    assert lib.archive_write_close(writer) == 0
    assert backend.can_open(archive)
    listing = backend.list_archive(archive)
    assert (listing.format_name, listing.warnings) == (shown, [])
    assert unpack(backend, archive, tmp_path / "ut").ok
    assert (tmp_path / "ut/brev.txt").read_bytes() == b"hej"


def test_a_zip_by_another_name_can_be_added_to(
    backend: Backends, archive: Path, tree: Path
) -> None:
    book = archive.rename(archive.with_suffix(".cbz"))
    make(backend, book, tree / "@list")
    assert "@list" in names(backend, book)


def test_what_the_programs_cannot_reach(tree: Path, tmp_path: Path) -> None:
    from day41.backends.libarchive.client import ask
    from day41.process import landlock

    if not landlock.supported():
        pytest.skip("no Landlock")
    stage, beside = tmp_path / "stage", tmp_path / "beside"
    stage.mkdir()
    beside.mkdir()
    request = {"do": "create", "format": "tar", "filter": "", "options": [], "total": 1}
    request["items"] = [[str(tree / "@list"), "a"]]
    for folder in (stage, beside):
        job = request | {"out": str(folder / "a.tar")}
        if folder == stage:
            ask(job, ["/"], [str(stage)], cwd=stage)
        else:
            with pytest.raises(ArchiveError):
                ask(job, ["/"], [str(stage)], cwd=stage)
    assert (stage / "a.tar").exists()
    assert not list(beside.iterdir())
    if SEVEN:
        engine = SevenZipBackend()
        hidden = tmp_path / "hidden.7z"
        subprocess.run([SEVEN, "a", hidden, tree], capture_output=True, check=True)
        arguments = ["l", "-spd", "--", str(hidden)]
        assert engine._run(arguments, None, [str(hidden)], [])[0].exit_code == 0
        assert engine._run(arguments, None, [str(stage)], [])[0].exit_code != 0


# Limits on what may be unpacked (ADR 0011)


def limited(room: int) -> Backends:
    """Backends that may unpack about ``room`` bytes, whatever is written."""
    # The reserve is a tenth of the free space on a small disk, else 256 MiB.
    free = room + UNPACK_RESERVE if room >= 9 * UNPACK_RESERVE else -(-room * 10 // 9)
    assert room <= unpack_limit(free) < room + 1024
    return Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend(lambda _: free))


def test_zip_unpacking_past_the_free_space(tmp_path: Path) -> None:
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as made:
        made.writestr("big", bytes(20 << 20))
    with pytest.raises(ArchiveError) as caught:
        unpack(limited(1 << 20), archive, tmp_path / "out")
    assert caught.value.kind is ErrorKind.LIMIT
    assert os.listdir(tmp_path / "out") == []
    assert unpack(limited(30 << 20), archive, tmp_path / "out").ok
    assert (tmp_path / "out" / "big").stat().st_size == 20 << 20


def test_too_many_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as made:
        for number in range(2000):
            made.writestr(str(number), "x")
    monkeypatch.setattr("day41.backends.libarchive.backend.UNPACK_ENTRIES", 1000)
    with pytest.raises(ArchiveError) as caught:
        unpack(limited(1 << 30), archive, tmp_path / "out")
    assert caught.value.kind is ErrorKind.LIMIT
    assert "more files" in caught.value.detail
    assert os.listdir(tmp_path / "out") == []
    monkeypatch.setattr("day41.backends.libarchive.backend.UNPACK_ENTRIES", 2000)
    assert unpack(limited(1 << 30), archive, tmp_path / "out").files_done == 2000


@needs_7z
def test_7z_unpacking_past_a_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "big").write_bytes(os.urandom(30 << 20))
    (tmp_path / "small").write_bytes(b"x")
    archive = tmp_path / "a.7z"
    command = [SEVEN, "a", "-mx=0", archive, tmp_path / "big", tmp_path / "small"]
    subprocess.run(command, capture_output=True, check=True)
    backend = Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())
    assert unpack(backend, archive, tmp_path / "fine").ok
    module = "day41.backends.sevenzip.backend"
    for name, value, said in (
        ("unpack_limit", lambda _: 1 << 20, "free space"),
        ("UNPACK_ENTRIES", 1, "more files"),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(f"{module}.{name}", value)
            control = JobControl()
            wanted = ExtractOptions(archive, tmp_path / "out")
            with pytest.raises(ArchiveError) as caught:
                backend.extract(wanted, quiet, control, lambda _: None)
        assert caught.value.kind is ErrorKind.LIMIT
        assert said in caught.value.detail
        assert not control.cancel.is_set()
        assert os.listdir(tmp_path / "out") == []


def _running(program: Path) -> bool:
    """Whether a process whose command line names ``program`` exists. Read from /proc,
    since a minimal container has no pgrep."""
    wanted = str(program).encode()
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            command = Path(entry.path, "cmdline").read_bytes()
        except OSError:
            continue
        if wanted in command:
            return True
    return False


@pytest.mark.parametrize("limit", ["bytes", "files"])
def test_7z_is_stopped_while_it_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    # Stands in for a 7z that would go on writing for a long time.
    body = {
        "bytes": "while :; do printf '%01048576d' 0 >> big; sleep 0.05; done",
        "files": ": > a; : > b; : > c; sleep 60",
    }[limit]
    fake = tmp_path / "7z"
    fake.write_text(f"#!/bin/sh\n{body}\n")
    fake.chmod(0o700)
    module = "day41.backends.sevenzip.backend"
    monkeypatch.setattr(f"{module}.unpack_limit", lambda _: 4 << 20)
    monkeypatch.setattr(f"{module}.UNPACK_ENTRIES", 2)
    archive = tmp_path / "a.7z"
    archive.write_bytes(b"7z\xbc\xaf\x27\x1c")
    backend = Backends(RarBackend(), SevenZipBackend(str(fake)), LibarchiveBackend())
    started = time.monotonic()
    with pytest.raises(ArchiveError) as caught:
        unpack(backend, archive, tmp_path / "out")
    assert caught.value.kind is ErrorKind.LIMIT
    assert time.monotonic() - started < 5
    assert not _running(fake)
    assert os.listdir(tmp_path / "out") == []
