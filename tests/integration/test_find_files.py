"""Searching real files and real archives. No test here needs ``rar``."""

import bz2
import gzip
import lzma
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core import find as module
from day41.core import quickread
from day41.core.find import FindOptions, FindSummary, Hit, Skip, check, find, name_filter
from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.operations import CreateOptions, JobControl, Report


class NoRar:
    """Stands in for the RAR backend, which these files never need."""

    creatable = ()

    def can_open(self, archive: Path) -> bool:
        return False


@pytest.fixture(scope="module")
def backend() -> Backends:
    return Backends(NoRar(), SevenZipBackend(), LibarchiveBackend())  # type: ignore[arg-type]


class Search:
    def __init__(self, backend: object, spare: Path) -> None:
        self.backend, self.spare = backend, spare
        self.hits: list[Hit] = []
        self.summary = FindSummary()
        self.cancel = threading.Event()

    def __call__(self, place: Path, **options: object) -> set[str]:
        self.hits = []
        self.summary = find(
            FindOptions(place, **options),  # type: ignore[arg-type]
            self.backend,  # type: ignore[arg-type]
            self.folder,
            self.hits.append,
            lambda _: None,
            self.cancel,
        )
        assert not self.spare.exists() or not list(self.spare.iterdir())  # nothing left behind
        shown = (f"{h.path}/{h.inner}" if h.inner else h.path for h in self.hits)
        return {os.path.relpath(path, place) for path in shown}

    def folder(self) -> Path:
        self.spare.mkdir(exist_ok=True)
        made = self.spare / str(time.monotonic_ns())
        made.mkdir()
        return made


@pytest.fixture
def search(backend: Backends, tmp_path: Path) -> Search:
    return Search(backend, tmp_path / "spare")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    top = tmp_path / "top"
    (top / "sub").mkdir(parents=True)
    (top / "Brev åt mor.txt").write_text("Hej, ÄLSKADE mor", "utf-8")
    (top / "sub" / "old.txt").write_bytes("Räksmörgås".encode("cp1252"))
    (top / "sub" / "wide.txt").write_bytes("Räksmörgås".encode("utf-16-le"))
    (top / "sub" / "data.bin").write_bytes(b"\x00\x01PK\x03\x04\xff")
    (top / ".secret.txt").write_text("räksmörgås")
    return top


def pack(backend: Backends, archive: Path, *sources: Path, password: str | None = None) -> Path:
    options = CreateOptions(archive, list(sources), password=password)
    assert backend.create(options, lambda _: None, JobControl()).ok
    return archive


@pytest.mark.parametrize(
    ("masks", "yes", "no"),
    [
        ("*.txt", ["a.txt", "B.TXT"], ["a.txt.gz", "txt"]),
        ("brev", ["Mitt Brev.odt"], ["bre v"]),
        ("*.jpg; *.png", ["a.JPG", "b.png"], ["c.gif"]),
        ('"a b"', ["xa b.txt"], ["ab"]),
        ("a[1].txt", ["a[1].txt"], ["a1.txt"]),
        ("?.c", ["x.c"], ["xx.c"]),
        ("*.*", ["Makefile"], []),
        ("", ["anything"], []),
        ("ÅÄÖ", ["xåäöx"], ["aao"]),
    ],
)
def test_masks(masks: str, yes: list[str], no: list[str]) -> None:
    wanted = name_filter(masks)
    assert all(map(wanted, yes)) and not any(map(wanted, no))


def test_names_on_disk(search: Search, tree: Path) -> None:
    assert search(tree, names="*.txt") == {"Brev åt mor.txt", "sub/old.txt", "sub/wide.txt"}
    assert search(tree, names="*.txt", subfolders=False) == {"Brev åt mor.txt"}
    assert ".secret.txt" in search(tree, names="*.txt", hidden=True)
    assert search(tree, names="sub") == {"sub"}


def test_text_in_every_common_encoding_whatever_the_case(search: Search, tree: Path) -> None:
    assert search(tree, text="räkSMÖRgås") == {"sub/old.txt", "sub/wide.txt"}
    assert search(tree, text="räkSMÖRgås", match_case=True) == set()
    assert search(tree, text="älskade") == {"Brev åt mor.txt"}
    assert search(tree, text="älskade", names="*.bin") == set()


@pytest.mark.parametrize("text", ["å", "ß", "The Åx", "ÅÄÖåäö", "€5", "ŷ", "a" * 40, "i İ"])
def test_quick_look_never_hides_a_match(search: Search, tmp_path: Path, text: str) -> None:
    place = tmp_path / "words"
    place.mkdir()
    written = {}
    for number, form in enumerate((text, text.lower(), text.upper())):
        for encoding in ("utf-8", "utf-16-le", "cp1252"):
            data = form.encode(encoding, "ignore")
            if len(form) == len(text) and data.decode(encoding) == form:
                written[f"{number}{encoding}"] = data
    for name, data in written.items():
        (place / name).write_bytes(b"\xc3 the \x00" + data + b"\xa5")
    assert search(place, text=text) == set(written)


def test_hex(search: Search, tree: Path) -> None:
    assert search(tree, hex="50 4b 03 04") == {"sub/data.bin"}
    with pytest.raises(ValueError):
        check(FindOptions(tree, hex="5"))


@pytest.mark.parametrize("offset", [-6, -5, -1, 0, 1])
def test_text_across_a_block_boundary(search: Search, tmp_path: Path, offset: int) -> None:
    place = tmp_path / "big"
    place.mkdir()
    (place / "f").write_bytes(b"x" * (module._CHUNK + offset) + b"needle" + b"y" * 10)
    assert search(place, text="NEEDLE") == {"f"}


@pytest.mark.parametrize("suffix", ["zip", "7z", "tar", "tar.gz", "tar.zst"])
def test_inside_archives(search: Search, backend: Backends, tree: Path, suffix: str) -> None:
    pack(backend, tree / f"a.{suffix}", tree / "Brev åt mor.txt", tree / "sub")
    inner = f"a.{suffix}/sub/old.txt"
    assert search(tree, names="old*") == {"sub/old.txt", inner}
    assert search(tree, names="old*", archives=False) == {"sub/old.txt"}
    assert search(tree, text="räksmörgås") == {
        "sub/old.txt",
        "sub/wide.txt",
        inner,
        f"a.{suffix}/sub/wide.txt",
    }
    assert search.summary.skipped == []


def test_one_archive_and_one_folder_in_it(search: Search, backend: Backends, tree: Path) -> None:
    archive = pack(backend, tree / "a.zip", tree / "Brev åt mor.txt", tree / "sub")
    assert search(archive, names="*.txt") == {"Brev åt mor.txt", "sub/old.txt", "sub/wide.txt"}
    assert search(archive, names="*.txt", inside="sub") == {"sub/old.txt", "sub/wide.txt"}
    assert search(archive, names="*.txt", subfolders=False) == {"Brev åt mor.txt"}
    assert search(archive, text="mor", inside="sub") == set()


def test_single_packed_file(search: Search, tmp_path: Path) -> None:
    place = tmp_path / "gz"
    place.mkdir()
    (place / "log.txt").write_text("needle")
    subprocess.run(["gzip", str(place / "log.txt")], check=True)
    assert search(place, text="needle") == {"log.txt.gz/log.txt"}
    assert search(place, names="*.txt") == {"log.txt.gz/log.txt"}
    assert search(place, names="*.txt", text="needle") == {"log.txt.gz/log.txt"}
    assert search(place, names="*.gz", text="needle") == set()


def test_reading_here_finds_what_the_worker_finds(
    search: Search, backend: Backends, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = tmp_path / "logs"
    place.mkdir()
    text = b"one needle \x00\xff\n" * 100
    (place / "in").write_bytes(text)
    zipped = pack(backend, tmp_path / "a.zip", place / "in").read_bytes()
    tarred = pack(backend, tmp_path / "a.tar", place / "in").read_bytes()
    (place / "in").unlink()
    packed = gzip.compress(text)
    made = {
        "a.log.gz": packed,
        "b.LOG.BZ2": bz2.compress(text),
        "c.log.xz": lzma.compress(text),
        "two.gz": gzip.compress(b"nee") + gzip.compress(b"dle"),
        "no.gz": gzip.compress(b"nothing"),
        "empty.gz": gzip.compress(b""),
        "cut.gz": packed[:-5],
        "junk.gz": packed + b"junk",
        "junk.xz": lzma.compress(text) + b"junk",
        "tar.gz.bz2": packed,  # not what its name says
        "hidden-tar.gz": gzip.compress(tarred),
        "zip.gz": zipped,
        "packed-zip.gz": gzip.compress(zipped),
        "..gz": packed,
    }
    zstd = pytest.importorskip("compression.zstd") if sys.version_info >= (3, 14) else None
    if zstd:
        made["d.log.zst"] = zstd.compress(text)
    for name, data in made.items():
        (place / name).write_bytes(data)

    def everything() -> list[object]:
        result: list[object] = []
        for options in ({"text": "NEEDLE", "hidden": True}, {"hex": "00 ff", "hidden": True}):
            search(place, **options)
            result += [search.hits, search.summary]
        return result

    asked: set[str] = set()
    real = backend.list_archive

    def noted(archive: Path, password: str | None = None) -> ArchiveListing:
        asked.add(archive.name)
        return real(archive, password)

    with monkeypatch.context() as patch:
        patch.setattr(backend, "list_archive", noted)
        quick = everything()
    assert not asked & {"a.log.gz", "b.LOG.BZ2", "c.log.xz", "two.gz", "no.gz", "d.log.zst"}
    assert {"cut.gz", "empty.gz", "hidden-tar.gz", "zip.gz"} <= asked
    assert (str(place / "cut.gz"), Skip.DAMAGED) in search.summary.skipped
    read = []
    monkeypatch.setattr(quickread, "inner_name", lambda name: read.append(name))
    assert everything() == quick
    assert read  # the worker did it this time
    names = {os.path.basename(hit.path) for hit in quick[0]}  # type: ignore[attr-defined]
    assert {"a.log.gz", "b.LOG.BZ2", "c.log.xz", "two.gz"} <= names


@pytest.mark.parametrize("suffix", ["zip", "7z"])
def test_passwords_are_never_asked_for(
    search: Search, backend: Backends, tree: Path, suffix: str
) -> None:
    archive = pack(backend, tree / f"a.{suffix}", tree / "sub", password="rätt")
    assert search(tree, text="räksmörgås") == {"sub/old.txt", "sub/wide.txt"}
    assert search.summary.skipped == [(str(archive), Skip.PASSWORD)]
    found = search(archive, text="räksmörgås", password="rätt")
    assert found == {"sub/old.txt", "sub/wide.txt"} and not search.summary.skipped


def test_damaged_archive_is_told(search: Search, tmp_path: Path) -> None:
    place = tmp_path / "bad"
    place.mkdir()
    (place / "a.zip").write_bytes(b"PK\x03\x04" + b"\xff" * 200)
    assert search(place, names="x") == set()
    assert search.summary.skipped_count == 1


def test_links_and_pipes_are_not_followed(search: Search, tree: Path, tmp_path: Path) -> None:
    (tmp_path / "outside.txt").write_text("needle")
    (tree / "loop").symlink_to(tree)
    (tree / "link.txt").symlink_to(tmp_path / "outside.txt")
    os.mkfifo(tree / "pipe")
    assert search(tree, text="needle") == set()
    assert search(tree, names="link") == {"link.txt"}


def test_unreadable_folder_is_told(search: Search, tree: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    (tree / "sub").chmod(0)
    try:
        search(tree, names="old")
        assert search.summary.skipped == [(str(tree / "sub"), Skip.UNREADABLE)]
    finally:
        (tree / "sub").chmod(0o700)


def test_limit_and_stop(search: Search, tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "HIT_LIMIT", 2)
    assert len(search(tree)) == 2
    assert search.summary.limited and not search.summary.cancelled
    search.cancel.set()
    assert search(tree) == set() and search.summary.cancelled


class Hostile:
    """Lies about sizes and names, and unpacks slowly without end."""

    def __init__(self, entries: list[ArchiveEntry]) -> None:
        self.entries, self.stopped = entries, False

    def can_open(self, archive: Path) -> bool:
        return True

    def list_archive(self, archive: Path, password: str | None = None) -> ArchiveListing:
        return ArchiveListing(archive, "ZIP", self.entries)

    def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        self.stopped = control.cancel.wait(5)
        return Report()


def test_unpacking_stops_when_the_disk_fills_up(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = Hostile([ArchiveEntry("a", size=1), ArchiveEntry("b", size=1 << 60)])
    search = Search(reader, tmp_path / "spare")
    free = iter([module._KEEP_FREE * 3])

    class Usage:
        @property
        def free(self) -> int:
            return next(free, 0)

    monkeypatch.setattr("day41.core.find.shutil.disk_usage", lambda _: Usage())
    archive = tree / "a.zip"
    archive.write_bytes(b"x")
    assert search(archive, text="q") == set()
    assert reader.stopped
    assert search.summary.skipped == [
        (f"{archive}/b", Skip.TOO_LARGE),
        (str(archive), Skip.TOO_LARGE),
    ]


def test_stop_reaches_the_unpacking(tree: Path, tmp_path: Path) -> None:
    reader = Hostile([ArchiveEntry("../../a", size=1)])
    search = Search(reader, tmp_path / "spare")
    threading.Timer(0.2, search.cancel.set).start()
    archive = tree / "a.zip"
    archive.write_bytes(b"x")
    search(archive, text="q")
    assert reader.stopped and search.summary.cancelled


def test_a_name_that_leads_out_is_not_followed(tree: Path, tmp_path: Path) -> None:
    class Quick(Hostile):
        def extract(self, options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
            return Report()

    (tree / "a").write_text("needle")
    names = ["../../../top/a", str(tree / "a")]
    search = Search(Quick([ArchiveEntry(n, size=1) for n in names]), tmp_path / "spare")
    archive = tree / "x.zip"
    archive.write_bytes(b"x")
    assert search(archive, text="needle") == set()
    assert search.summary.skipped_count == 2


@pytest.mark.engine
@pytest.mark.parametrize("solid", [False, True])
def test_inside_rar_and_its_volumes(tree: Path, tmp_path: Path, solid: bool) -> None:
    from day41.backends.rar.backend import RarBackend

    rar = RarBackend()
    if not rar.creatable:
        pytest.skip("needs rar")
    (tree / "noise").write_bytes(os.urandom(300_000))
    options = CreateOptions(tree / "a.rar", [tree / "noise", tree / "sub"], solid=solid)
    options.volume_bytes = 100_000
    assert rar.create(options, lambda _: None, JobControl()).ok
    assert len(list(tree.glob("a.part*.rar"))) > 2
    search = Search(Backends(rar), tmp_path / "spare")
    found = {f for f in search(tree, text="räksmörgås") if ".rar" in f}
    assert found == {"a.part1.rar/sub/old.txt", "a.part1.rar/sub/wide.txt"}
    assert not search.summary.skipped


@pytest.mark.parametrize("fails", ["list_archive", "extract"])
def test_one_odd_archive_does_not_end_the_search(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise ValueError("surprise")

    reader = Hostile([ArchiveEntry("a", size=1)])
    monkeypatch.setattr(reader, fails, broken)
    monkeypatch.setattr(reader, "can_open", lambda path: path.suffix == ".zip")
    (tree / "a.zip").write_bytes(b"x")
    search = Search(reader, tmp_path / "spare")
    assert search(tree, text="räksmörgås") == {"sub/old.txt", "sub/wide.txt"}
    assert search.summary.skipped == [(str(tree / "a.zip"), Skip.DAMAGED)]


@pytest.mark.parametrize("suffix", ["zip", "7z"])
def test_searching_while_archives_are_created(
    search: Search, backend: Backends, tree: Path, tmp_path: Path, suffix: str
) -> None:
    pack(backend, tree / f"a.{suffix}", tree / "sub")
    source = tmp_path / "noise"
    source.write_bytes(os.urandom(3_000_000))
    stop, made = threading.Event(), []

    def work() -> None:
        while not stop.is_set():
            made.append(pack(backend, tmp_path / f"{len(made)}.{suffix}", source))

    worker = threading.Thread(target=work)
    worker.start()
    try:
        for _ in range(3):
            found = search(tree, text="räksmörgås")
            assert {f"a.{suffix}/sub/old.txt", f"a.{suffix}/sub/wide.txt"} <= found
            assert not search.summary.skipped
    finally:
        stop.set()
        worker.join()
    assert made
    for archive in made:
        assert backend.test(archive, None, lambda _: None, JobControl()).ok
