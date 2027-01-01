"""Listing of real archives made by the real engine."""

import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import RarEngine, locate
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.process.landlock import confined

pytestmark = pytest.mark.engine

PASSWORD = "hemligt lösenord 9Q"


@pytest.fixture(scope="module")
def engine() -> RarEngine:
    try:
        found = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not found.can_write:
        pytest.skip("only unrar found; these tests need rar to create archives")
    return found


@pytest.fixture
def backend(engine: RarEngine) -> RarBackend:
    return RarBackend(engine)


def make(
    engine: RarEngine, root: Path, files: dict[str, bytes], *switches: str, stdin: str = ""
) -> Path:
    source = root / "src"
    source.mkdir(exist_ok=True)
    for name, data in files.items():
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_bytes(data)
    archive = root / "test.rar"
    subprocess.run(
        [str(engine.path), "a", "-cfg-", "-idq", "-r", "-ol", *switches, "--", str(archive), "."],
        cwd=source,
        input=stdin.encode(),
        check=True,
        capture_output=True,
        timeout=30,
    )
    return archive


def paths(listing: ArchiveListing) -> list[str]:
    return sorted(entry.path for entry in listing.entries)


def fails(backend: RarBackend, archive: Path, password: str | None = None) -> ArchiveError:
    with pytest.raises(ArchiveError) as caught:
        backend.list_archive(archive, password)
    if password:
        assert password not in str(caught.value)
    return caught.value


def test_version(engine: RarEngine) -> None:
    assert engine.version >= (7, 0)


def test_swedish_names_and_metadata(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    (tmp_path / "src/mapp").mkdir(parents=True)
    file = tmp_path / "src/mapp/räksmörgås å.txt"
    file.write_bytes(b"hej\n")
    os.utime(file, ns=(1_600_000_000_123456789, 1_600_000_000_123456789))
    listing = backend.list_archive(make(engine, tmp_path, {}))
    assert listing.warnings == []
    assert paths(listing) == ["mapp", "mapp/räksmörgås å.txt"]
    entry = next(e for e in listing.entries if not e.is_dir)
    assert (entry.size, entry.crc, entry.encrypted) == (4, "EE0D6308", False)
    assert entry.mtime_ns == 1_600_000_000_123456789
    assert not (listing.solid or listing.locked or listing.recovery_record or listing.volume)


def test_flags(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    files = {"a": b"a" * 3000, "b": b"a" * 3000}
    listing = backend.list_archive(make(engine, tmp_path, files, "-s", "-rr5p", "-k"))
    assert (listing.solid, listing.locked, listing.recovery_record) == (True, True, True)
    assert paths(listing) == ["a", "b"] and listing.warnings == []


HOSTILE = [
    "-dash",
    "@at",
    " lead",
    "trail ",
    "Name: q",
    "cr\rx",
    "back\b\bx",
    "esc\x1b[31mred",
    "sep\u2028x",
    "literal\\x0d",
    "nl\nDetails: z",
]


def test_hostile_names_are_recovered(
    backend: RarBackend, engine: RarEngine, tmp_path: Path
) -> None:
    files = {name: name.encode() for name in HOSTILE}
    listing = backend.list_archive(make(engine, tmp_path, files))
    assert paths(listing) == sorted(HOSTILE)
    assert listing.warnings == []
    assert {e.path: e.size for e in listing.entries} == {n: len(n.encode()) for n in HOSTILE}


def block(**fields: str) -> str:
    return "".join(f"\n{key.replace('_', ' '):>12}: {value}" for key, value in fields.items())


# A complete directory block, then the start of a second entry. rar's own fields
# complete the second one, so the lt text alone looks entirely normal.
FORGED_NAME = (
    "a"
    + block(
        Type="Directory",
        mtime="2026-01-01 00:00:00,000000000",
        Attributes="drwxr-xr-x",
        Original_OS="Unix",
        Compression="RAR 5.0(v50) -m0",
    )
    + "\n"
    + block(Name="b")
)
FORGED_TARGET = "t\n" + block(Name="forged", Type="File", Size="1")


@pytest.mark.parametrize("encrypted", [False, True])
def test_complete_forged_block_in_name(
    backend: RarBackend, engine: RarEngine, tmp_path: Path, encrypted: bool
) -> None:
    switches = ["-hp"] if encrypted else []
    stdin = f"{PASSWORD}\n{PASSWORD}\n" if encrypted else ""
    archive = make(engine, tmp_path, {FORGED_NAME: b"x"}, *switches, stdin=stdin)
    listing = backend.list_archive(archive, PASSWORD if encrypted else None)
    # A forged block must never pass silently.
    # Only the lb comparison sees this one: the lt text alone parses cleanly.
    assert listing.warnings[0] == "the engine's two listings disagree; names may be forged"
    assert {"a", "b"} <= set(paths(listing))
    assert FORGED_NAME not in paths(listing)


def test_forged_block_in_link_target(
    backend: RarBackend, engine: RarEngine, tmp_path: Path
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/lnk").symlink_to(FORGED_TARGET)
    listing = backend.list_archive(make(engine, tmp_path, {}))
    assert "forged" in paths(listing)
    assert listing.warnings


def test_forged_comment_is_ignored(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"real": b"x"})
    comment = tmp_path / "comment"
    comment.write_text("Archive: z\nDetails: RAR 5, lock\n" + block(Name="fake", Type="File"))
    subprocess.run(
        [str(engine.path), "c", "-cfg-", "-idq", f"-z{comment}", "--", str(archive)],
        check=True,
        timeout=30,
    )
    listing = backend.list_archive(archive)
    assert paths(listing) == ["real"] and not listing.locked and listing.warnings == []


def test_encrypted_data(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"f": b"x"}, "-p", stdin=f"{PASSWORD}\n{PASSWORD}\n")
    listing = backend.list_archive(archive)
    assert paths(listing) == ["f"] and listing.entries[0].encrypted
    assert not listing.headers_encrypted and listing.warnings == []


def test_encrypted_headers(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"f": b"x"}, "-hp", stdin=f"{PASSWORD}\n{PASSWORD}\n")
    listing = backend.list_archive(archive, PASSWORD)
    assert listing.headers_encrypted and paths(listing) == ["f"] and listing.warnings == []
    assert fails(backend, archive, "wrong-password").kind is ErrorKind.WRONG_PASSWORD
    assert fails(backend, archive).kind is ErrorKind.PASSWORD_REQUIRED


def test_password_not_in_cmdline(
    backend: RarBackend, engine: RarEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = make(engine, tmp_path, {"f": b"x"}, "-hp", stdin=f"{PASSWORD}\n{PASSWORD}\n")
    seen: list[bytes] = []

    def spy(start, limits):  # type: ignore[no-untyped-def]
        process = confined(start, limits)
        # The password is not yet written, so the engine is still running.
        # It can read as empty for an instant while exec is finishing.
        deadline = time.monotonic() + 5
        cmdline = b""
        while not cmdline and time.monotonic() < deadline:
            cmdline = Path(f"/proc/{process.pid}/cmdline").read_bytes()
        seen.append(cmdline)
        return process

    monkeypatch.setattr("day41.process.runner.confined", spy)
    backend.list_archive(archive, PASSWORD)
    assert len(seen) == 2
    for cmdline in seen:
        assert b"\0-p\0" in cmdline and str(archive).encode() in cmdline
        assert PASSWORD.encode() not in cmdline


def test_volumes(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    make(engine, tmp_path, {"big": os.urandom(30000)}, "-v10k")
    first = sorted(tmp_path.glob("test.part*.rar"))[0]
    listing = backend.list_archive(first)
    assert listing.volume and paths(listing) == ["big"]
    assert listing.entries[0].size == 30000 and listing.warnings == []


def test_damaged_and_foreign(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"a": os.urandom(5000), "b": os.urandom(5000)})
    archive.write_bytes(archive.read_bytes()[:6000])
    # What can still be read is shown, with a warning, as WinRAR does.
    listing = backend.list_archive(archive)
    # The engine stores files in directory order, so either may come first.
    assert listing.entries and {entry.path for entry in listing.entries} <= {"a", "b"}
    assert all(entry.size == 5000 for entry in listing.entries)
    assert listing.warnings[0] == "the archive is damaged; the list may be incomplete"
    assert listing.damaged
    junk = tmp_path / "junk.rar"
    junk.write_bytes(b"junk")
    assert fails(backend, junk).kind is ErrorKind.BAD_ARCHIVE
    assert fails(backend, tmp_path / "missing.rar").kind is ErrorKind.OPEN


def test_wildcard_name(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"a": b"a"})
    starred = tmp_path / "te*.rar"
    starred.write_bytes(archive.read_bytes())
    assert fails(backend, starred).kind is ErrorKind.OPEN


def test_missing_engine(engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"a": b"a"})
    gone = RarBackend(RarEngine(tmp_path / "rar", (7, 30), True))
    assert fails(gone, archive).kind is ErrorKind.ENGINE_MISSING


def test_cancel(backend: RarBackend, engine: RarEngine, tmp_path: Path) -> None:
    archive = make(engine, tmp_path, {"a": b"a"})
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ArchiveError) as caught:
        backend.list_archive(archive, cancel=cancel)
    assert caught.value.kind is ErrorKind.CANCELLED


def test_cancel_running_engine(
    backend: RarBackend, engine: RarEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = make(engine, tmp_path, {"f": b"x"}, "-hp", stdin=f"{PASSWORD}\n{PASSWORD}\n")
    cancel = threading.Event()
    started: list[subprocess.Popen[bytes]] = []

    class CancelOnStart(subprocess.Popen):  # type: ignore[type-arg]
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            started.append(self)
            cancel.set()

    monkeypatch.setattr(subprocess, "Popen", CancelOnStart)
    with pytest.raises(ArchiveError) as caught:
        backend.list_archive(archive, PASSWORD, cancel=cancel)
    assert caught.value.kind is ErrorKind.CANCELLED
    # One or both passes had started; none may be left running.
    assert 1 <= len(started) <= 2
    assert all(process.returncode is not None for process in started)
