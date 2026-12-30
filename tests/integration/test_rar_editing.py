"""Editing, the remaining options and Linux properties, with the real engine."""

import base64
import hashlib
import json
import os
import random
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

from day41.backends.base import Capability
from day41.backends.rar import linux
from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import RarEngine, locate
from day41.core.metadata import MEMBER_NAME, MetadataFinding, find_metadata
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    ExtractMode,
    ExtractOptions,
    JobControl,
    Overwrite,
    PathMode,
    Progress,
    Report,
    UpdateMode,
)
from day41.license.api import LicenseState

pytestmark = pytest.mark.engine

PASSWORD = "hemligt lösenord 9Q"
ODD = ["a1", "a*", "@x", "-y", "n\nl", "z", "dir/f", "dir/sub/g"]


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


def ignore(progress: Progress) -> None:
    pass


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(root: Path, names: list[str]) -> Path:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"content of {name}")
    return root


def files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if not p.is_dir())


def pack(backend: RarBackend, archive: Path, sources: list[Path], **options: object) -> Report:
    job = CreateOptions(archive, sources, **options)  # type: ignore[arg-type]
    return backend.create(job, ignore, JobControl())


def unpack(backend: RarBackend, archive: Path, out: Path, **options: object) -> Report:
    job = ExtractOptions(archive, out, **options)  # type: ignore[arg-type]
    return backend.extract(job, ignore, JobControl(), lambda _: None)


def listing(backend: RarBackend, archive: Path, password: str | None = None) -> ArchiveListing:
    found = backend.list_archive(archive, password)
    if password is None:
        assert not any(entry.encrypted for entry in found.entries)
    return found


def names(backend: RarBackend, archive: Path, password: str | None = None) -> list[str]:
    return sorted(e.path for e in listing(backend, archive, password).entries if not e.is_dir)


def refused(action, kind: ErrorKind, archive: Path) -> None:
    before = digest(archive)
    with pytest.raises(ArchiveError) as caught:
        action()
    assert caught.value.kind is kind, caught.value
    assert digest(archive) == before
    assert not list(archive.parent.glob(".day41-*"))


def odd(backend: RarBackend, tmp_path: Path) -> Path:
    root = write(tmp_path / "src", ODD)
    subprocess.run(
        [str(backend.engine.path), "a", "-cfg-", "-idq", "-r", "--", "../a.rar", "."],
        cwd=root,
        check=True,
        capture_output=True,
        timeout=30,
    )
    return tmp_path / "a.rar"


@pytest.mark.parametrize("chosen", [["n\nl"], ["@x", "-y"], ["dir"], ["a1"]])
def test_delete_exactly(backend: RarBackend, tmp_path: Path, chosen: list[str]) -> None:
    archive = odd(backend, tmp_path)
    backend.delete(archive, chosen, None, ignore, JobControl())
    left = [n for n in ODD if not any(n == c or n.startswith(c + "/") for c in chosen)]
    assert names(backend, archive) == sorted(left)


def test_delete_refusals(backend: RarBackend, tmp_path: Path) -> None:
    archive = odd(backend, tmp_path)
    job = JobControl()
    # "a*" as a mask would also take "a1".
    refused(lambda: backend.delete(archive, ["a*"], None, ignore, job), ErrorKind.USAGE, archive)
    every = [e.path for e in listing(backend, archive).entries]
    refused(lambda: backend.delete(archive, every, None, ignore, job), ErrorKind.USAGE, archive)
    refused(lambda: backend.delete(archive, ["no"], None, ignore, job), ErrorKind.NO_FILES, archive)


@pytest.mark.parametrize("old,new", [("dir", "new/place"), ("-y", "@w"), ("n\nl", "rad")])
def test_rename(backend: RarBackend, tmp_path: Path, old: str, new: str) -> None:
    archive = odd(backend, tmp_path)
    backend.rename(archive, old, new, None, ignore, JobControl())
    expected = [new + n[len(old) :] if n == old or n.startswith(old + "/") else n for n in ODD]
    assert names(backend, archive) == sorted(expected)


def test_rename_refusals(backend: RarBackend, tmp_path: Path) -> None:
    archive = odd(backend, tmp_path)
    for new, kind in (
        ("z", ErrorKind.CREATE),
        ("dir", ErrorKind.CREATE),
        ("/abs", ErrorKind.USAGE),
        ("../up", ErrorKind.USAGE),
        ("q*", ErrorKind.USAGE),
    ):
        refused(
            lambda n=new: backend.rename(archive, "a1", n, None, ignore, JobControl()),
            kind,
            archive,
        )


def test_comment_and_lock(backend: RarBackend, tmp_path: Path) -> None:
    archive = odd(backend, tmp_path)
    text = "hej \x1b[31m\nrad två"
    backend.set_comment(archive, text, None, ignore, JobControl())
    assert listing(backend, archive).comment.rstrip("\n") == text
    backend.set_comment(archive, "", None, ignore, JobControl())
    assert listing(backend, archive).comment == ""
    refused(
        lambda: backend.set_comment(archive, "x" * 70_000, None, ignore, JobControl()),
        ErrorKind.USAGE,
        archive,
    )
    backend.lock(archive, None, ignore, JobControl())
    assert listing(backend, archive).locked
    for action in (
        lambda: backend.delete(archive, ["a1"], None, ignore, JobControl()),
        lambda: backend.set_comment(archive, "x", None, ignore, JobControl()),
        lambda: backend.lock(archive, None, ignore, JobControl()),
    ):
        refused(action, ErrorKind.LOCKED, archive)


@pytest.mark.parametrize("hide", [False, True])
def test_edit_encrypted_solid(backend: RarBackend, tmp_path: Path, hide: bool) -> None:
    root = write(tmp_path / "src", ["a", "b", "c"])
    archive = tmp_path / "a.rar"
    pack(
        backend, archive, sorted(root.iterdir()), solid=True, password=PASSWORD, encrypt_names=hide
    )
    backend.delete(archive, ["a"], PASSWORD, ignore, JobControl())
    backend.rename(archive, "b", "d", PASSWORD, ignore, JobControl())
    backend.set_comment(archive, "kommentar", PASSWORD, ignore, JobControl())
    found = listing(backend, archive, PASSWORD)
    assert sorted(e.path for e in found.entries) == ["c", "d"]
    assert all(e.encrypted for e in found.entries) and found.comment.strip() == "kommentar"
    assert unpack(backend, archive, tmp_path / "out", password=PASSWORD).ok
    assert (tmp_path / "out/d").read_text() == "content of b"


def test_edit_refuses_volumes_and_late_license(
    backend: RarBackend, engine: RarEngine, tmp_path: Path
) -> None:
    (tmp_path / "big").write_bytes(os.urandom(250_000))
    pack(backend, tmp_path / "v.rar", [tmp_path / "big"], volume_bytes=100_000)
    first = tmp_path / "v.part1.rar"
    refused(
        lambda: backend.set_comment(first, "x", None, ignore, JobControl()), ErrorKind.USAGE, first
    )
    late = RarBackend(engine, Fixed(41))
    with pytest.raises(ArchiveError) as caught:
        late.lock(first, None, ignore, JobControl())
    assert caught.value.detail == "license required"
    assert Capability.EDIT in backend.capabilities


def test_cancel_while_editing(backend: RarBackend, tmp_path: Path) -> None:
    for number in range(3):
        (tmp_path / f"f{number}").write_bytes(random.Random(number).randbytes(4_000_000))
    archive = tmp_path / "a.rar"
    pack(backend, archive, [tmp_path / f"f{n}" for n in range(3)], solid=True)
    control = JobControl()

    # A deletion reports no percentages, so the cancel comes from a timer.
    threading.Timer(0.15, control.stop).start()
    refused(
        lambda: backend.delete(archive, ["f0"], None, ignore, control), ErrorKind.CANCELLED, archive
    )


def sample(tmp_path: Path) -> Path:
    root = write(tmp_path / "src", ["d/f.txt", "d/sub/g.log", "d/x.zip"])
    return root / "d"


def test_masks_store_only_and_path_modes(backend: RarBackend, tmp_path: Path) -> None:
    d = sample(tmp_path)
    (d / "f.txt").write_text("a" * 1000)
    (d / "x.zip").write_text("b" * 1000)
    pack(backend, tmp_path / "a.rar", [d], exclude=["*.log"], store_only=["*.zip"], level=5)
    found = {e.path: e for e in listing(backend, tmp_path / "a.rar").entries}
    assert "d/sub/g.log" not in found
    assert found["d/x.zip"].packed_size == 1000 and found["d/f.txt"].packed_size < 100
    pack(backend, tmp_path / "n.rar", [d], path_mode=PathMode.NONE)
    assert names(backend, tmp_path / "n.rar") == ["f.txt", "g.log", "x.zip"]
    pack(backend, tmp_path / "f.rar", [d / "f.txt"], path_mode=PathMode.FULL)
    assert names(backend, tmp_path / "f.rar") == [str(d / "f.txt").lstrip("/")]
    with pytest.raises(ArchiveError):
        pack(backend, tmp_path / "m.rar", [d], exclude=["@list"])


def test_stored_options(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path, ["f"])
    os.utime(tmp_path / "f", ns=(1_700_000_000_000000000, 1_600_000_000_000000000))
    (tmp_path / "s").symlink_to("f")
    os.link(tmp_path / "f", tmp_path / "h")
    sources = [tmp_path / "f", tmp_path / "s", tmp_path / "h"]
    pack(
        backend,
        tmp_path / "a.rar",
        sources,
        comment="hej",
        blake2=True,
        hard_links=True,
        store_owner=True,
        threads=1,
        quick_open=True,
        identical_as_references=True,
    )
    found = listing(backend, tmp_path / "a.rar")
    entries = {e.path: e for e in found.entries}
    assert found.comment.strip() == "hej"
    assert entries["s"].link_target == "f"
    assert len(entries["f"].crc or "") == 64
    assert {entries["f"].link_target, entries["h"].link_target} in ({None, "f"}, {None, "h"})
    pack(backend, tmp_path / "b.rar", sources[:2], store_mtime=False, follow_symlinks=True)
    followed = {e.path: e for e in listing(backend, tmp_path / "b.rar").entries}
    assert followed["s"].link_target is None and followed["s"].size == followed["f"].size
    assert followed["f"].mtime_ns is None
    limit = 1_650_000_000_000000000
    pack(backend, tmp_path / "old.rar", [tmp_path / "f"], older_than_ns=limit)
    assert names(backend, tmp_path / "old.rar") == ["f"]
    with pytest.raises(ArchiveError) as caught:
        pack(backend, tmp_path / "new.rar", [tmp_path / "f"], newer_than_ns=limit)
    assert caught.value.kind is ErrorKind.NO_FILES


def test_keep_versions_and_skip_existing(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path, ["f"])
    archive = tmp_path / "a.rar"
    pack(backend, archive, [tmp_path / "f"])
    (tmp_path / "f").write_text("changed and longer")
    pack(backend, archive, [tmp_path / "f"], update_mode=UpdateMode.SKIP_EXISTING)
    assert [e.size for e in listing(backend, archive).entries] == [len("content of f")]
    write(tmp_path, ["g"])
    both = [tmp_path / "f", tmp_path / "g"]
    pack(backend, archive, both, update_mode=UpdateMode.SKIP_EXISTING)
    sizes = {e.path: e.size for e in listing(backend, archive).entries}
    assert sizes == {"f": len("content of f"), "g": len("content of g")}
    pack(backend, archive, [tmp_path / "f"], keep_versions=0)
    assert names(backend, archive) == ["f", "f;1", "g"]


def test_synchronize(backend: RarBackend, tmp_path: Path) -> None:
    d = write(tmp_path / "src", ["d/a", "d/b"]) / "d"
    archive = tmp_path / "a.rar"
    pack(backend, archive, [d])
    sync = {"update_mode": UpdateMode.SYNCHRONIZE}
    assert pack(backend, archive, [d], **sync).ok  # nothing to do
    (d / "a").unlink()
    (d / "c").write_text("c")
    pack(backend, archive, [d], **sync)
    assert names(backend, archive) == ["d/b", "d/c"]
    refused(lambda: pack(backend, archive, [tmp_path / "nothing"], **sync), ErrorKind.OPEN, archive)
    (d / "b").write_text("changed")
    (d / "b").chmod(0)
    refused(lambda: pack(backend, archive, [d], **sync), ErrorKind.OPEN, archive)
    (d / "b").chmod(0o600)


@pytest.mark.parametrize("after", [AfterArchiving.DELETE, AfterArchiving.WIPE])
def test_after_archiving(backend: RarBackend, tmp_path: Path, after: AfterArchiving) -> None:
    d = sample(tmp_path)
    pack(backend, tmp_path / "a.rar", [d], exclude=["*.log"], after=after)
    assert files(d) == ["sub/g.log"]
    assert names(backend, tmp_path / "a.rar") == ["d/f.txt", "d/x.zip"]


def test_sources_survive_trouble(backend: RarBackend, tmp_path: Path) -> None:
    d = sample(tmp_path)
    os.mkfifo(d / "pipe")
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(d / "sock"))
    server.close()
    out = pack(backend, tmp_path / "a.rar", [d], after=AfterArchiving.DELETE)
    assert out.worst is ErrorKind.WARNING
    assert sum("pipe, socket or device" in line for line in out.problems) == 2
    assert files(d) == ["f.txt", "pipe", "sock", "sub/g.log", "x.zip"]
    with pytest.raises(ArchiveError) as caught:
        pack(backend, tmp_path / "p.rar", [d / "pipe"])
    assert caught.value.kind is ErrorKind.NO_FILES


def test_changed_source_survives(backend: RarBackend, tmp_path: Path) -> None:
    (tmp_path / "f").write_bytes(os.urandom(3_000_000))
    changed: list[bool] = []

    def change(progress: Progress) -> None:
        if not changed:
            changed.append(True)
            time.sleep(0.5)
            os.utime(tmp_path / "f")

    job = CreateOptions(tmp_path / "a.rar", [tmp_path / "f"], after=AfterArchiving.DELETE)
    out = backend.create(job, change, JobControl())
    assert changed and not out.ok and (tmp_path / "f").exists()


def test_extract_modes(backend: RarBackend, tmp_path: Path) -> None:
    d = sample(tmp_path)
    pack(backend, tmp_path / "a.rar", [d])
    out = tmp_path / "out"
    write(out, ["d/f.txt"])
    os.utime(out / "d/f.txt", (1, 1))
    report = unpack(
        backend, tmp_path / "a.rar", out, mode=ExtractMode.FRESHEN, overwrite=Overwrite.REPLACE
    )
    assert files(out) == ["d/f.txt"] and report.files_done == 1
    report = unpack(backend, tmp_path / "a.rar", out, mode=ExtractMode.UPDATE)
    assert files(out) == ["d/f.txt", "d/sub/g.log", "d/x.zip"]
    assert (report.files_done, report.files_skipped) == (2, 1)


def test_extract_paths(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path / "src", ["d/f", "d/sub/f"])
    pack(backend, tmp_path / "a.rar", [tmp_path / "src/d"])
    unpack(backend, tmp_path / "a.rar", tmp_path / "flat", path_mode=PathMode.NONE)
    assert files(tmp_path / "flat") == ["f", "f(1)"]
    unpack(backend, tmp_path / "a.rar", tmp_path / "rel", path_mode=PathMode.RELATIVE, base="d/sub")
    assert files(tmp_path / "rel") == ["f"]
    assert (tmp_path / "rel/f").read_text() == "content of d/sub/f"


@pytest.mark.parametrize("volumes", [None, 100_000])
def test_delete_archive(backend: RarBackend, tmp_path: Path, volumes: int | None) -> None:
    (tmp_path / "f").write_bytes(os.urandom(250_000))
    (tmp_path / "set").mkdir()
    pack(backend, tmp_path / "set/a.rar", [tmp_path / "f"], volume_bytes=volumes)
    first = tmp_path / "set" / ("a.part1.rar" if volumes else "a.rar")
    kept = unpack(backend, first, tmp_path / "o1", delete_archive=True, entries=["f"])
    assert not kept.ok and first.exists()
    assert unpack(backend, first, tmp_path / "o2", delete_archive=True).ok
    assert os.listdir(tmp_path / "set") == []
    assert digest(tmp_path / "o2/f") == digest(tmp_path / "f")


def properties(tmp_path: Path) -> Path:
    d = write(tmp_path / "src", ["d/f.txt", "d/g"]) / "d"
    try:
        os.setxattr(d / "f.txt", "user.tag", b"r\x00d")
    except OSError:
        pytest.skip("no user attributes on this file system")
    os.setxattr(d, "user.folder", b"yes")
    acl = struct.pack("<I", 2) + b"".join(
        struct.pack("<HHI", tag, perm, who)
        for tag, perm, who in [
            (1, 6, 0xFFFFFFFF),
            (2, 4, 0),
            (4, 4, 0xFFFFFFFF),
            (16, 4, 0xFFFFFFFF),
            (32, 4, 0xFFFFFFFF),
        ]
    )
    os.setxattr(d / "g", "system.posix_acl_access", acl)
    with (d / "hole").open("wb") as stream:
        stream.truncate(2_000_000)
        stream.seek(1_000_000)
        stream.write(b"data")
    (d / "f.txt").chmod(0o400)
    return d


def check_properties(source: Path, out: Path, folder: str = "d", name: str = "f.txt") -> None:
    got = out / folder
    assert os.getxattr(got / name, "user.tag") == b"r\x00d"
    assert os.getxattr(got, "user.folder") == b"yes"
    assert (got / name).stat().st_mode & 0o777 == 0o400
    assert os.getxattr(got / "g", "system.posix_acl_access") == os.getxattr(
        source / "g", "system.posix_acl_access"
    )
    assert digest(got / "hole") == digest(source / "hole")
    assert (got / "hole").stat().st_blocks * 512 < 1_000_000
    assert (got / "hole").stat().st_mtime_ns == (source / "hole").stat().st_mtime_ns
    assert not (out / MEMBER_NAME).exists()


@pytest.mark.parametrize(
    "options",
    [{}, {"solid": True, "password": PASSWORD}, {"volume_bytes": 100_000}],
    ids=["plain", "solid-password", "volumes"],
)
def test_linux_round_trip(backend: RarBackend, tmp_path: Path, options: dict[str, object]) -> None:
    d = properties(tmp_path)
    assert find_metadata([d], threading.Event()) == MetadataFinding(2, 1, 1)
    if "volume_bytes" in options:
        (d / "big").write_bytes(os.urandom(250_000))
    assert pack(backend, tmp_path / "a.rar", [d], keep_linux_metadata=True, **options).ok
    # The engine pads the part number by its guess of how many there will be.
    first = sorted(tmp_path.glob("a*.rar"))[0]
    password = options.get("password")
    found = listing(backend, first, password)  # type: ignore[arg-type]
    extra = [e for e in found.entries if e.path == MEMBER_NAME]
    assert len(extra) == 1 and extra[0].encrypted == bool(password)
    assert unpack(backend, first, tmp_path / "out", password=password).ok
    check_properties(d, tmp_path / "out")
    unpack(backend, first, tmp_path / "some", password=password, entries=["d/f.txt"])
    assert os.getxattr(tmp_path / "some/d/f.txt", "user.tag") == b"r\x00d"
    assert files(tmp_path / "some") == ["d/f.txt"]
    unpack(backend, first, tmp_path / "off", password=password, restore_linux_metadata=False)
    assert (tmp_path / "off" / MEMBER_NAME).exists()
    assert "user.tag" not in os.listxattr(tmp_path / "off/d/f.txt")


def test_linux_kept_through_edits(backend: RarBackend, tmp_path: Path) -> None:
    d = properties(tmp_path)
    archive = tmp_path / "a.rar"
    pack(backend, archive, [d], keep_linux_metadata=True, solid=True)
    backend.rename(archive, "d/f.txt", "d/new", None, ignore, JobControl())
    backend.rename(archive, "d", "e", None, ignore, JobControl())
    unpack(backend, archive, tmp_path / "out")
    check_properties(d, tmp_path / "out", "e", "new")
    (d / "more").write_text("m")
    os.setxattr(d / "more", "user.m", b"1")
    pack(backend, archive, [d / "more"], keep_linux_metadata=True)
    unpack(backend, archive, tmp_path / "up")
    assert os.getxattr(tmp_path / "up/more", "user.m") == b"1"
    assert os.getxattr(tmp_path / "up/e/new", "user.tag") == b"r\x00d"
    pack(backend, archive, [d / "more"], update_mode=UpdateMode.SYNCHRONIZE)
    assert names(backend, archive) == ["more"]


def test_delete_drops_properties(backend: RarBackend, tmp_path: Path) -> None:
    d = properties(tmp_path)
    archive = tmp_path / "a.rar"
    pack(backend, archive, [d], keep_linux_metadata=True)
    backend.delete(archive, ["d/f.txt"], None, ignore, JobControl())
    unpack(backend, archive, tmp_path / "out", restore_linux_metadata=False)
    kept = json.loads((tmp_path / "out" / MEMBER_NAME).read_text())["items"]
    assert "d/f.txt" not in kept and "d/g" in kept


def test_reserved_name(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path, [MEMBER_NAME])
    with pytest.raises(ArchiveError) as caught:
        pack(backend, tmp_path / "a.rar", [tmp_path / MEMBER_NAME], keep_linux_metadata=True)
    assert caught.value.kind is ErrorKind.USAGE
    pack(backend, tmp_path / "a.rar", [tmp_path / MEMBER_NAME])
    out = unpack(backend, tmp_path / "a.rar", tmp_path / "out")
    assert out.problems == [f"{MEMBER_NAME} is faulty and was not applied"]
    assert (tmp_path / "out" / MEMBER_NAME).read_text() == f"content of {MEMBER_NAME}"


def document(items: str) -> str:
    return '{"day41": 1, "items": ' + items + "}"


VALUE = base64.b64encode(b"v").decode()


def attribute(name: str) -> str:
    return json.dumps({"f": {"attributes": {name: VALUE}}})


HOSTILE = {
    "oversized": document("{}") + " " * linux.LIMIT,
    "nested": "[" * 100_000,
    "types": document("[]"),
    "dotdot": document('{"../x": {}}'),
    "absolute": document('{"/etc": {}}'),
    "security": document(attribute("security.x")),
    "trusted": document(attribute("trusted.x")),
    "duplicate": document('{"f": {}, "f": {}}'),
    "unknown": document('{"f": {"mode": 4095}}'),
    "bad-acl": document(json.dumps({"f": {"acl_access": VALUE}})),
}


@pytest.mark.parametrize("case", HOSTILE)
def test_hostile_extra_file(tmp_path: Path, case: str) -> None:
    (tmp_path / "m").write_text(HOSTILE[case])
    assert linux.read(tmp_path / "m") is None
    (tmp_path / "l").symlink_to("m")
    assert linux.read(tmp_path / "l") is None


def test_extra_file_never_touches_links(backend: RarBackend, tmp_path: Path) -> None:
    write(tmp_path, ["outside"])
    src = tmp_path / "src"
    src.mkdir()
    (src / "l").symlink_to("../outside")
    (src / MEMBER_NAME).write_text(document(json.dumps({"l": {"attributes": {"user.x": VALUE}}})))
    subprocess.run(
        [str(backend.engine.path), "a", "-cfg-", "-idq", "-ol", "--", "../a.rar", "l", MEMBER_NAME],
        cwd=src,
        check=True,
        capture_output=True,
        timeout=30,
    )
    unpack(backend, tmp_path / "a.rar", tmp_path / "out")
    assert "user.x" not in os.listxattr(tmp_path / "outside")


def test_archive_keeps_its_own_tags(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", ["a", "b"])
    archive = tmp_path / "x.rar"
    pack(backend, archive, [root / "a", root / "b"])
    os.setxattr(archive, "user.xdg.tags", b"viktigt")
    backend.delete(archive, ["a"], None, ignore, JobControl())
    assert os.getxattr(archive, "user.xdg.tags") == b"viktigt"
    assert names(backend, archive) == ["b"]


def test_edit_encrypted_with_properties(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", ["a", "b"])
    for name in ("a", "b"):
        os.setxattr(root / name, "user.note", name.encode())
    archive = tmp_path / "x.rar"
    sources = [root / "a", root / "b"]
    pack(backend, archive, sources, password=PASSWORD, keep_linux_metadata=True)
    assert all(entry.encrypted for entry in listing(backend, archive, PASSWORD).entries)
    backend.delete(archive, ["a"], PASSWORD, ignore, JobControl())
    backend.rename(archive, "b", "c", PASSWORD, ignore, JobControl())
    found = listing(backend, archive, PASSWORD).entries
    assert all(entry.encrypted for entry in found)
    assert sorted(entry.path for entry in found) == [MEMBER_NAME, "c"]
    unpack(backend, archive, tmp_path / "out", password=PASSWORD)
    assert os.getxattr(tmp_path / "out/c", "user.note") == b"b"


def test_followed_link_is_not_deleted_as_its_target(backend: RarBackend, tmp_path: Path) -> None:
    root = write(tmp_path / "src", ["real"])
    outside = write(tmp_path / "outside", ["kept"])
    (root / "link").symlink_to(outside / "kept")
    archive = tmp_path / "x.rar"
    pack(backend, archive, [root], follow_symlinks=True, after=AfterArchiving.DELETE)
    assert (outside / "kept").is_file()
