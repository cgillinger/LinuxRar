"""Creating, extracting and testing with the real engine."""

import datetime
import hashlib
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from day41.backends.base import Capability
from day41.backends.rar import create as create_module
from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import RarEngine, locate
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    Conflict,
    CreateOptions,
    Decision,
    ExtractOptions,
    JobControl,
    Overwrite,
    Progress,
    Report,
    UpdateMode,
)
from day41.license.api import LicenseState

pytestmark = pytest.mark.engine

PASSWORD = "hemligt lösenord 9Q"
FILES = {
    "räksmörgås å.txt": b"hej\n" * 500,
    "tom": b"",
    "mapp/-x": b"1",
    "mapp/@y": b"2",
    "mapp/s*r": b"3",
    "mapp/q?[z]": b"4",
    "mapp/ny\nrad": b"5",
}


@pytest.fixture(scope="module")
def engine() -> RarEngine:
    try:
        found = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not found.can_write:
        pytest.skip("only unrar found; these tests need rar")
    return found


class Fixed:
    def __init__(self, day: int) -> None:
        self.day = day

    def state(self) -> LicenseState:
        return LicenseState(registered=False, day=self.day)

    def import_key(self, source: Path) -> LicenseState:
        raise NotImplementedError


@pytest.fixture
def backend(engine: RarEngine) -> RarBackend:
    return RarBackend(engine, Fixed(1))


def write(root: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    return root


def tree(root: Path) -> dict[str, str]:
    """Every file with its hash, links with their target, empty folders."""
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = Path(folder, name)
            key = str(path.relative_to(root))
            if path.is_symlink():
                found[key] = "-> " + os.readlink(path)
            elif path.is_file():
                found[key] = hashlib.sha256(path.read_bytes()).hexdigest()
            elif not os.listdir(path):
                found[key] = "folder"
    return found


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ignore(progress: Progress) -> None:
    pass


def never(conflict: Conflict) -> None:
    raise AssertionError(f"unexpected conflict: {conflict.target}")


def pack(backend: RarBackend, archive: Path, *sources: Path, **options: object) -> Report:
    job = CreateOptions(archive, list(sources), **options)  # type: ignore[arg-type]
    return backend.create(job, ignore, JobControl())


def unpack(
    backend: RarBackend, archive: Path, destination: Path, on_conflict=never, **options: object
) -> Report:
    job = ExtractOptions(archive, destination, **options)  # type: ignore[arg-type]
    return backend.extract(job, ignore, JobControl(), on_conflict)


def fails(action, kind: ErrorKind) -> ArchiveError:
    with pytest.raises(ArchiveError) as caught:
        action()
    assert caught.value.kind is kind, caught.value
    assert PASSWORD not in str(caught.value)
    return caught.value


def rar(engine: RarEngine, cwd: Path, *args: str) -> None:
    subprocess.run(
        [str(engine.path), args[0], "-cfg-", "-idq", *args[1:]],
        cwd=cwd,
        check=True,
        capture_output=True,
        timeout=30,
    )


def sources(tmp_path: Path) -> list[Path]:
    root = write(tmp_path / "src", FILES)
    (root / "tomt").mkdir()
    return [root / "räksmörgås å.txt", root / "tom", root / "mapp", root / "tomt"]


@pytest.mark.parametrize(
    "options",
    [{"level": level} for level in range(6)] + [{"solid": True}, {"recovery_percent": 5}],
)
def test_round_trip(backend: RarBackend, tmp_path: Path, options: dict[str, object]) -> None:
    out = pack(backend, tmp_path / "a.rar", *sources(tmp_path), test_after=True, **options)
    assert out.ok and out.problems == []
    listing = backend.list_archive(tmp_path / "a.rar")
    assert listing.solid == bool(options.get("solid"))
    assert not any(entry.encrypted for entry in listing.entries)
    assert listing.recovery_record == ("recovery_percent" in options)
    assert unpack(backend, tmp_path / "a.rar", tmp_path / "out").ok
    assert tree(tmp_path / "out") == tree(tmp_path / "src")
    assert sorted(os.listdir(tmp_path)) == ["a.rar", "out", "src"]


def test_volumes_and_merged_listing(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", {"big": os.urandom(500_000), "liten": b"x"})
    out = pack(
        backend,
        tmp_path / "v.rar",
        root / "big",
        root / "liten",
        volume_bytes=200_000,
        recovery_percent=3,
        test_after=True,
    )
    assert out.ok
    assert sorted(os.listdir(tmp_path)) == ["src", "v.part1.rar", "v.part2.rar", "v.part3.rar"]
    assert all(p.stat().st_size <= 200_000 for p in tmp_path.glob("v.part*"))
    listing = backend.list_archive(tmp_path / "v.part1.rar")
    assert listing.warnings == []
    assert sorted((e.path, e.size) for e in listing.entries) == [("big", 500_000), ("liten", 1)]
    assert unpack(backend, tmp_path / "v.part1.rar", tmp_path / "out").ok
    assert tree(tmp_path / "out") == tree(root)
    fails(
        lambda: pack(backend, tmp_path / "v.rar", root / "liten", volume_bytes=200_000),
        ErrorKind.CREATE,
    )
    (tmp_path / "v.part3.rar").unlink()
    short = backend.list_archive(tmp_path / "v.part1.rar")
    assert short.warnings[0] == "a volume is missing; the list is incomplete"


@pytest.mark.parametrize("hide", [False, True])
def test_passwords(backend: RarBackend, tmp_path: Path, hide: bool) -> None:
    root = write(tmp_path / "src", {"hemlig": os.urandom(3_000_000)})
    seen: list[bytes] = []
    control = JobControl()

    def watch(progress: Progress) -> None:
        for entry in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                line = entry.read_bytes()
            except OSError:
                continue
            if b"out.rar" in line:
                seen.append(line)

    job = CreateOptions(
        tmp_path / "a.rar",
        [root / "hemlig"],
        password=PASSWORD,
        encrypt_names=hide,
        test_after=True,
    )
    assert backend.create(job, watch, control).ok
    assert seen and all(PASSWORD.encode() not in line for line in seen)
    assert unpack(backend, job.archive, tmp_path / "out", password=PASSWORD).ok
    assert tree(tmp_path / "out") == tree(root)
    assert backend.test(job.archive, PASSWORD, ignore, JobControl()).ok
    for password, kind in (
        (None, ErrorKind.PASSWORD_REQUIRED),
        ("fel", ErrorKind.WRONG_PASSWORD),
    ):
        fails(lambda p=password: unpack(backend, job.archive, tmp_path / "no", password=p), kind)
        fails(lambda p=password: backend.test(job.archive, p, ignore, JobControl()), kind)
    assert os.listdir(tmp_path / "no") == []


def test_update_modes(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", {"d/a": b"old", "d/b": b"b"})
    archive = root / "d/in.rar"  # inside its own source
    pack(backend, archive, root / "d")

    def sizes() -> dict[str, int]:
        return {e.path: e.size for e in backend.list_archive(archive).entries if not e.is_dir}

    assert sizes() == {"d/a": 3, "d/b": 1}
    # The staging folder, inside the source, was not packed.
    stored = sorted(e.path for e in backend.list_archive(archive).entries)
    assert stored == ["d", "d/a", "d/b"]
    (root / "d/a").write_bytes(b"newer")
    os.utime(root / "d/a", (time.time() + 100,) * 2)
    (root / "d/c").write_bytes(b"cc")
    pack(backend, archive, root / "d", update_mode=UpdateMode.FRESHEN)
    assert sizes() == {"d/a": 5, "d/b": 1}
    pack(backend, archive, root / "d", update_mode=UpdateMode.ADD_UPDATE)
    assert sizes() == {"d/a": 5, "d/b": 1, "d/c": 2}
    (root / "d/b").write_bytes(b"replaced")
    os.utime(root / "d/b", (1, 1))
    pack(backend, archive, root / "d", update_mode=UpdateMode.ADD_REPLACE)
    assert sizes() == {"d/a": 5, "d/b": 8, "d/c": 2}
    assert sorted(os.listdir(root / "d")) == ["a", "b", "c", "in.rar"]


def test_sources_that_cannot_be_packed(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", {"s*r": b"1", "star": b"2", "d/ok": b"3"})
    fails(lambda: pack(backend, tmp_path / "a.rar", root / "s*r"), ErrorKind.WILDCARD)
    (root / "d" / os.fsdecode(b"\xff")).write_bytes(b"x")
    fails(lambda: pack(backend, tmp_path / "a.rar", root / "d"), ErrorKind.ENCODING)
    fails(lambda: pack(backend, tmp_path / "a.rar", root / "missing"), ErrorKind.OPEN)
    (tmp_path / "other").write_text("not an archive")
    fails(lambda: pack(backend, tmp_path / "other", root / "star"), ErrorKind.CREATE)
    fails(lambda: pack(backend, tmp_path / "other", tmp_path / "other"), ErrorKind.USAGE)
    assert sorted(os.listdir(tmp_path)) == ["other", "src"]


def test_target_that_appears_meanwhile_is_kept(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", {"a": os.urandom(100_000)})
    target = tmp_path / "a.rar"

    def intrude(progress: Progress) -> None:
        target.write_bytes(b"someone else's")

    with pytest.raises(ArchiveError) as caught:
        backend.create(CreateOptions(target, [root / "a"]), intrude, JobControl())
    assert caught.value.kind is ErrorKind.CREATE
    assert target.read_bytes() == b"someone else's"
    assert sorted(os.listdir(tmp_path)) == ["a.rar", "src"]


def test_memory_need(backend: RarBackend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert create_module.memory_need(1 << 30) == 7 << 30
    assert create_module.memory_need(64 << 30) == 96 << 30
    monkeypatch.setattr(create_module, "available_memory", lambda: 100 << 20)
    write(tmp_path, {"a": b"1"})
    error = fails(
        lambda: pack(backend, tmp_path / "a.rar", tmp_path / "a", dictionary_bytes=32 << 20),
        ErrorKind.MEMORY,
    )
    assert error.detail == "this dictionary needs about 224 MB, 100 MB is available"
    monkeypatch.undo()
    assert pack(backend, tmp_path / "a.rar", tmp_path / "a", dictionary_bytes=1 << 20).ok


def big(tmp_path: Path) -> tuple[Path, Path]:
    """A source and an archive that take the engine a few seconds at most."""
    block = os.urandom(1 << 20)
    root = write(tmp_path / "src", {f"f{n}": block * 8 for n in range(4)})
    return root, tmp_path / "old.rar"


def stopped_children() -> list[str]:
    found = []
    for entry in Path("/proc").glob("[0-9]*/stat"):
        try:
            state, parent = entry.read_text().rsplit(")", 1)[1].split()[:2]
        except OSError:
            continue
        if int(parent) == os.getpid():
            found.append(state)
    return found


@pytest.mark.parametrize("job", ["create", "update", "extract"])
def test_pause_then_cancel(backend: RarBackend, tmp_path: Path, job: str) -> None:
    root, archive = big(tmp_path)
    pack(backend, archive, root / "f0", level=0)
    before = digest(archive)
    control = JobControl()
    states: list[str] = []

    def stop_later() -> None:
        time.sleep(0.4)
        states.extend(stopped_children())
        control.stop()

    def pause(progress: Progress) -> None:
        if not control.paused and not control.cancel.is_set():
            control.pause()
            threading.Thread(target=stop_later).start()

    with pytest.raises(ArchiveError) as caught:
        if job == "extract":
            options = ExtractOptions(archive, tmp_path / "out")
            backend.extract(options, pause, control, never)
        else:
            target = archive if job == "update" else tmp_path / "new.rar"
            backend.create(CreateOptions(target, [root], level=5), pause, control)
    assert caught.value.kind is ErrorKind.CANCELLED
    assert states == ["T"]
    assert stopped_children() == []
    assert digest(archive) == before
    expected = ["old.rar", "out", "src"] if job == "extract" else ["old.rar", "src"]
    assert sorted(os.listdir(tmp_path)) == expected
    assert job != "extract" or os.listdir(tmp_path / "out") == []


def test_pause_and_resume(backend: RarBackend, tmp_path: Path) -> None:
    root, archive = big(tmp_path)
    control = JobControl()
    paused: list[bool] = []

    def pause(progress: Progress) -> None:
        if not paused:
            paused.append(True)
            control.pause()
            threading.Timer(0.3, control.resume).start()

    assert backend.create(CreateOptions(archive, [root], level=1), pause, control).ok
    assert paused and unpack(backend, archive, tmp_path / "out").ok
    assert tree(tmp_path / "out/src") == tree(root)


def existing(tmp_path: Path, backend: RarBackend) -> tuple[Path, Path]:
    root = write(tmp_path / "src", {"d/f.txt": b"new", "d/g": b"new g"})
    pack(backend, tmp_path / "a.rar", root / "d")
    out = write(tmp_path / "out", {"d/f.txt": b"old", "d/mine": b"mine"})
    return tmp_path / "a.rar", out / "d"


@pytest.mark.parametrize(
    "mode,expected",
    [
        (Overwrite.REPLACE, {"f.txt": b"new"}),
        (Overwrite.SKIP, {"f.txt": b"old"}),
        (Overwrite.RENAME, {"f.txt": b"old", "f(1).txt": b"new"}),
    ],
)
def test_overwrite_modes(
    backend: RarBackend, tmp_path: Path, mode: Overwrite, expected: dict[str, bytes]
) -> None:
    archive, folder = existing(tmp_path, backend)
    out = unpack(backend, archive, tmp_path / "out", overwrite=mode)
    assert out.files_skipped == (mode is Overwrite.SKIP)
    found = {p.name: p.read_bytes() for p in folder.iterdir()}
    assert found == expected | {"g": b"new g", "mine": b"mine"}
    assert os.listdir(tmp_path / "out") == ["d"]


def test_ask(backend: RarBackend, tmp_path: Path) -> None:
    archive, folder = existing(tmp_path, backend)
    asked: list[Conflict] = []

    def cancel(conflict: Conflict) -> None:
        asked.append(conflict)

    fails(lambda: unpack(backend, archive, tmp_path / "out", cancel), ErrorKind.CANCELLED)
    assert [(c.target, c.existing_size, c.new_size) for c in asked] == [(folder / "f.txt", 3, 3)]
    assert sorted(os.listdir(folder)) == ["f.txt", "mine"]
    assert os.listdir(tmp_path / "out") == ["d"]
    unpack(backend, archive, tmp_path / "out", lambda _: Decision(Overwrite.REPLACE))
    assert (folder / "f.txt").read_bytes() == b"new"


def test_selection_never_overmatches(backend: RarBackend, tmp_path: Path) -> None:
    write(
        tmp_path / "src",
        {"a*": b"1", "a1": b"2", "dir/s/f": b"3", "dir/g": b"4", "-q": b"5", "@z": b"6"},
    )
    rar(backend.engine, tmp_path / "src", "a", "-r", "--", "../a.rar", ".")
    for number, (entries, expected) in enumerate(
        [
            (["a*"], ["a*"]),
            (["dir"], ["dir/g", "dir/s/f"]),
            (["dir/s/"], ["dir/s/f"]),
            (["-q", "@z"], ["-q", "@z"]),
        ]
    ):
        out = tmp_path / str(number)
        assert unpack(backend, tmp_path / "a.rar", out, entries=entries).ok
        assert sorted(tree(out)) == expected


def test_folder_times_and_read_only_folders(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", {"ro/f": b"1"})
    os.utime(root / "ro", (1_000_000_000,) * 2)
    (root / "ro").chmod(0o500)
    try:
        pack(backend, tmp_path / "a.rar", root / "ro")
    finally:
        (root / "ro").chmod(0o700)
    assert unpack(backend, tmp_path / "a.rar", tmp_path / "out").ok
    info = (tmp_path / "out/ro").stat()
    assert (info.st_mtime, info.st_mode & 0o777) == (1_000_000_000, 0o500)
    (tmp_path / "out/ro").chmod(0o700)


def test_traversal_names(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path / "src", {"f": b"1", "g": b"2"})
    rar(backend.engine, tmp_path / "src", "a", "-ap../../up", "--", "../a.rar", "f")
    rar(backend.engine, tmp_path / "src", "a", "--", "../a.rar", "g")
    rar(backend.engine, tmp_path, "rn", "a.rar", "g", "../../g2")
    stored = sorted(e.path for e in backend.list_archive(tmp_path / "a.rar").entries)
    assert stored == ["../../g2", "../../up/f"]
    deep = tmp_path / "x/y/z"
    assert unpack(backend, tmp_path / "a.rar", deep, entries=stored).ok
    assert sorted(tree(deep)) == ["g2", "up/f"]
    assert os.listdir(tmp_path / "x/y") == ["z"]


def test_hostile_links(backend: RarBackend, tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (tmp_path / "outside").mkdir()
    (src / "d").symlink_to("../outside")
    (src / "abs").symlink_to("/etc/passwd")
    rar(backend.engine, src, "a", "-ol", "--", "../a.rar", "d", "abs")
    (tmp_path / "s2").mkdir()
    (tmp_path / "s2/f").write_text("evil")
    rar(backend.engine, tmp_path / "s2", "a", "-apd", "--", "../a.rar", "f")
    out = unpack(backend, tmp_path / "a.rar", tmp_path / "out")
    assert out.worst is ErrorKind.WARNING and out.problems
    assert os.listdir(tmp_path / "outside") == []
    assert not (tmp_path / "out/d").is_symlink() and (tmp_path / "out/d/f").read_text() == "evil"
    assert not os.path.lexists(tmp_path / "out/abs")


def test_chain_of_links_cannot_leave(backend: RarBackend, tmp_path: Path) -> None:
    src = tmp_path / "src"
    (src / "s").mkdir(parents=True)
    (src / "s/up").symlink_to("..")
    (src / "s/out").symlink_to("up/..")
    rar(backend.engine, src, "a", "-ol", "--", "../a.rar", "s")
    unpack(backend, tmp_path / "a.rar", tmp_path / "out")
    root = os.path.realpath(tmp_path / "out")
    for link in ("s/up", "s/out"):
        if os.path.islink(tmp_path / "out" / link):
            assert os.path.realpath(tmp_path / "out" / link).startswith(root)
    assert not os.path.islink(tmp_path / "out/s/out")


def test_users_own_link_is_not_followed(backend: RarBackend, tmp_path: Path) -> None:
    archive, _ = existing(tmp_path, backend)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked/d").symlink_to(elsewhere)
    out = unpack(backend, archive, tmp_path / "linked", overwrite=Overwrite.SKIP)
    assert out.files_skipped == 1 and os.listdir(elsewhere) == []


@pytest.mark.parametrize("mode", [Overwrite.REPLACE, Overwrite.RENAME, Overwrite.ASK])
def test_users_own_link_is_never_replaced(
    backend: RarBackend, tmp_path: Path, mode: Overwrite
) -> None:
    src = write(tmp_path / "src", {"d/f": b"new", "g": b"g"})
    pack(backend, tmp_path / "a.rar", src / "d", src / "g")
    elsewhere = write(tmp_path / "elsewhere", {"f": b"mine"})
    out = tmp_path / "out"
    out.mkdir()
    (out / "d").symlink_to(elsewhere)
    result = unpack(backend, tmp_path / "a.rar", out, overwrite=mode)
    assert (out / "d").is_symlink() and (elsewhere / "f").read_bytes() == b"mine"
    assert (out / "g").read_bytes() == b"g"
    assert result.worst is not None and "linked folder" in result.problems[0]


def test_update_encrypted_archive(backend: RarBackend, tmp_path: Path) -> None:
    src = write(tmp_path / "src", {"one": b"1", "two": b"2"})
    archive = tmp_path / "a.rar"
    secret = {"password": "hemligt åäö", "encrypt_names": True}
    pack(backend, archive, src / "one", **secret)
    pack(backend, archive, src / "two", **secret)
    listing = backend.list_archive(archive, "hemligt åäö")
    assert {entry.path for entry in listing.entries} == {"one", "two"}
    before = digest(archive)
    wrong = CreateOptions(archive, [src / "two"], password="fel", encrypt_names=True)
    fails(lambda: backend.create(wrong, ignore, JobControl()), ErrorKind.WRONG_PASSWORD)
    assert digest(archive) == before


@pytest.mark.parametrize("keep", [False, True])
def test_damaged(backend: RarBackend, tmp_path: Path, keep: bool) -> None:
    root = write(tmp_path / "src", {"bin": os.urandom(200_000), "f": b"fine"})
    archive = tmp_path / "a.rar"
    pack(backend, archive, root / "bin", root / "f", level=0)
    data = bytearray(archive.read_bytes())
    data[5000:5004] = bytes(b ^ 0xFF for b in data[5000:5004])
    archive.write_bytes(data)
    tested = backend.test(archive, None, ignore, JobControl())
    assert tested.worst is ErrorKind.CHECKSUM
    assert any("checksum error" in line for line in tested.problems)
    out = unpack(backend, archive, tmp_path / "out", keep_broken=keep)
    assert out.worst is ErrorKind.CHECKSUM
    assert sorted(os.listdir(tmp_path / "out")) == (["bin", "f"] if keep else ["f"])


def test_disk_limit_on_extract(engine: RarEngine, tmp_path: Path) -> None:
    backend = RarBackend(engine, Fixed(1), free_space=lambda _: 1000)
    write(tmp_path, {"a": os.urandom(50_000)})
    pack(backend, tmp_path / "a.rar", tmp_path / "a")
    fails(lambda: unpack(backend, tmp_path / "a.rar", tmp_path / "out"), ErrorKind.LIMIT)
    assert os.listdir(tmp_path / "out") == []


def test_write_failure_on_create(engine: RarEngine, tmp_path: Path) -> None:
    write(tmp_path, {"a": os.urandom(500_000)})
    small = tmp_path / "rar"
    small.write_text(f'#!/bin/sh\nulimit -f 100\nexec "{engine.path}" "$@"\n')
    small.chmod(0o700)
    backend = RarBackend(RarEngine(small, engine.version, True), Fixed(1))
    with pytest.raises(ArchiveError) as caught:
        pack(backend, tmp_path / "a.rar", tmp_path / "a")
    assert caught.value.kind is ErrorKind.WRITE, caught.value
    assert sorted(os.listdir(tmp_path)) == ["a", "rar"]


def test_after_the_evaluation_period(engine: RarEngine, tmp_path: Path) -> None:
    write(tmp_path, {"a": b"1"})
    pack(RarBackend(engine, Fixed(40)), tmp_path / "a.rar", tmp_path / "a")
    late = RarBackend(engine, Fixed(41))
    assert pack(late, tmp_path / "b.rar", tmp_path / "a").ok  # reminded, not blocked
    assert late._reader().path.name == "unrar"
    assert late.list_archive(tmp_path / "a.rar").entries[0].path == "a"
    assert late.test(tmp_path / "a.rar", None, ignore, JobControl()).ok
    assert unpack(late, tmp_path / "a.rar", tmp_path / "out").ok
    assert (tmp_path / "out/a").read_bytes() == b"1"


def test_real_engine_trial_banner(engine: RarEngine, tmp_path: Path) -> None:
    from day41.license.service import RarLicense

    license = RarLicense(lambda: engine, lambda: datetime.date(2030, 1, 1))
    assert license.state() == LicenseState(registered=False, day=1)
    (tmp_path / "k").write_text("nonsense")
    fails(lambda: license.import_key(tmp_path / "k"), ErrorKind.USAGE)


def test_capabilities_and_missing_engine(
    backend: RarBackend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert Capability.CREATE | Capability.RECOVERY_RECORD in backend.capabilities
    reader = RarBackend(RarEngine(Path("unrar"), (7, 30), False), Fixed(1))
    assert reader.capabilities == Capability.LIST | Capability.TEST | Capability.EXTRACT
    monkeypatch.setenv("DAY41_RAR", str(tmp_path / "nothing"))
    (tmp_path / "a.rar").write_bytes(b"Rar!")
    none = RarBackend()
    assert none.capabilities == reader.capabilities
    fails(lambda: unpack(none, tmp_path / "a.rar", tmp_path / "o"), ErrorKind.ENGINE_MISSING)
    fails(lambda: pack(none, tmp_path / "b.rar", tmp_path / "a.rar"), ErrorKind.ENGINE_MISSING)


def test_no_password_means_no_encryption(backend: RarBackend, tmp_path: Path) -> None:
    src = write(tmp_path / "src", {"one": b"1", "two": b"2"})
    archive = tmp_path / "a.rar"
    pack(backend, archive, src / "one")
    pack(backend, archive, src / "two")
    entries = backend.list_archive(archive).entries
    assert len(entries) == 2 and not any(entry.encrypted for entry in entries)


def test_add_into_a_folder_of_the_archive(backend: RarBackend, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.txt").write_text("b")
    archive = tmp_path / "x.rar"
    quiet = JobControl()
    backend.create(CreateOptions(archive, [tmp_path / "a.txt"]), lambda _: None, quiet)
    options = CreateOptions(archive, [tmp_path / "b.txt"], into="deep/er")
    assert backend.create(options, lambda _: None, quiet).ok
    files = {e.path for e in backend.list_archive(archive).entries if not e.is_dir}
    assert files == {"a.txt", "deep/er/b.txt"}


@pytest.mark.parametrize("long_range", [True, False])
def test_the_engine_accepts_long_range_search(
    backend: RarBackend, tmp_path: Path, long_range: bool
) -> None:
    source = write(tmp_path / "in", {"a.txt": b"again and again\n" * 100})
    report = pack(backend, tmp_path / "a.rar", source / "a.txt", long_range=long_range)
    assert report.ok


def age(path: Path, days: float) -> Path:
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
    return path


def make(backend: RarBackend, archive: Path, sources: list[Path], **settings: object) -> Report:
    options = CreateOptions(archive, sources, **settings)  # type: ignore[arg-type]
    return backend.create(options, lambda _: None, JobControl())


def stored(backend: RarBackend, archive: Path) -> list[str]:
    return sorted(e.path for e in backend.list_archive(archive, None).entries)


def test_filter_by_age(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path, {"old": b"1", "new": b"2"})
    sources = [age(tmp_path / "old", 30), tmp_path / "new"]
    make(backend, tmp_path / "newer.rar", sources, newer_than="15d")
    assert stored(backend, tmp_path / "newer.rar") == ["new"]
    make(backend, tmp_path / "older.rar", sources, older_than="15d")
    assert stored(backend, tmp_path / "older.rar") == ["old"]
    for archive in ("none.rar", "newer.rar"):  # a new archive, and an existing one
        with pytest.raises(ArchiveError) as caught:
            make(backend, tmp_path / archive, sources, older_than="99d")
        assert caught.value.kind is ErrorKind.FILTERED_OUT
    assert not (tmp_path / "none.rar").exists()


@pytest.mark.parametrize("metadata", [False, True])
def test_archive_time(backend: RarBackend, tmp_path: Path, metadata: bool) -> None:
    write(tmp_path, {"a": b"1", "b": b"2", "c": b"3"})
    sources = [age(tmp_path / "a", 30), age(tmp_path / "b", 20)]
    if metadata:  # an extra member is written, which must not count or change the time
        for source in [*sources, tmp_path / "c"]:
            os.setxattr(source, "user.test", b"x")
    archive = tmp_path / "t.rar"
    settings: dict[str, object] = {"keep_linux_metadata": metadata}
    make(backend, archive, sources, newest_archive_time=True, **settings)
    assert abs(archive.stat().st_mtime - sources[1].stat().st_mtime) < 2
    # Updating it: first to the newest file, then keeping whatever it has.
    third = age(tmp_path / "c", 10)
    make(backend, archive, [third], newest_archive_time=True, **settings)
    assert abs(archive.stat().st_mtime - third.stat().st_mtime) < 2
    age(archive, 100)
    before = archive.stat().st_mtime
    (tmp_path / "a").write_bytes(b"changed")
    make(backend, archive, [tmp_path / "a"], keep_archive_time=True, **settings)
    assert abs(archive.stat().st_mtime - before) < 2


def test_age_filter_keeps_linux_metadata(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path, {"old": b"1"})
    source = age(tmp_path / "old", 30)
    os.setxattr(source, "user.test", b"x")
    make(backend, tmp_path / "a.rar", [source], older_than="15d", keep_linux_metadata=True)
    assert len(stored(backend, tmp_path / "a.rar")) == 2


def test_whole_seconds_and_delete(backend: RarBackend, tmp_path: Path) -> None:
    source = write(tmp_path, {"f": b"1"}) / "f"
    os.utime(source, ns=(1_600_000_000_700_000_000, 1_600_000_000_700_000_000))
    make(
        backend,
        tmp_path / "a.rar",
        [source],
        whole_seconds=True,
        after=AfterArchiving.DELETE,
    )
    entry = backend.list_archive(tmp_path / "a.rar", None).entries[0]
    assert entry.mtime_ns == 1_600_000_000_000_000_000
    assert not source.exists()


@pytest.mark.parametrize(
    "settings", [{"older_than": "15d"}, {"newer_than": "60d", "newest_archive_time": True}]
)
def test_volumes_say_when_a_filter_costs_the_linux_metadata(
    backend: RarBackend, tmp_path: Path, settings: dict[str, object]
) -> None:
    write(tmp_path, {"f": b"1"})
    source = age(tmp_path / "f", 30)
    os.setxattr(source, "user.test", b"x")
    report = make(
        backend,
        tmp_path / "v.rar",
        [source],
        volume_bytes=100_000,
        keep_linux_metadata=True,
        **settings,
    )
    assert any("Linux properties were not kept" in p for p in report.problems)
