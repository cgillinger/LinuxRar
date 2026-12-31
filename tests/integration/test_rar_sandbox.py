"""A stand-in for an engine that a hostile archive has taken over."""

import os
import shutil
from pathlib import Path

import pytest

from day41.backends.rar import sandbox
from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import locate
from day41.core.models import ArchiveError
from day41.core.operations import CreateOptions, ExtractOptions, JobControl
from day41.process import landlock

pytestmark = pytest.mark.skipif(not landlock.supported(), reason="the kernel has no Landlock")


@pytest.fixture
def backend() -> RarBackend:
    try:
        engine = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not engine.can_write:
        pytest.skip("only unrar found; these tests need rar")
    return RarBackend(engine)


HIJACKED = """#!/bin/bash
try() { if eval "$2" >/dev/null 2>&1; then echo "$1"; fi; }
try read-home "cat $OUT/secret"
try list-home "ls $OUT"
try write-home "touch $OUT/new"
try empty-home "true > $OUT/secret"
try delete-home "rm $OUT/victim"
try read-beside "cat $ARC/other"
try write-beside "touch $ARC/new"
try write-here "touch ./new"
try signal "kill -0 $PPID"
"""


@pytest.fixture
def hijacked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    for name in ("home", "arc", "work", "bin"):
        (tmp_path / name).mkdir()
    for name in ("secret", "victim"):
        (tmp_path / "home" / name).write_text("mine")
    (tmp_path / "arc" / "other").write_text("other")
    engine = tmp_path / "bin" / "rar"
    engine.write_text(HIJACKED)
    engine.chmod(0o755)
    monkeypatch.setenv("OUT", str(tmp_path / "home"))
    monkeypatch.setenv("ARC", str(tmp_path / "arc"))

    def attack(command: str) -> set[str]:
        argv = [str(engine), command, "--", str(tmp_path / "arc" / "a.rar")]
        return set(sandbox.run(argv, cwd=tmp_path / "work").stdout.decode().split())

    return attack


@pytest.mark.parametrize("command", ["lt", "lb", "t", "cw"])
def test_reading_commands_write_nothing(hijacked, command: str) -> None:  # type: ignore[no-untyped-def]
    assert hijacked(command) == {"read-beside"}


@pytest.mark.parametrize("command", ["x", "r", "rc"])
def test_unpacking_writes_only_in_its_folder(hijacked, command: str) -> None:  # type: ignore[no-untyped-def]
    assert hijacked(command) == {"read-beside", "write-here"}


@pytest.mark.parametrize("command", ["d", "rn", "c", "k", "rr5p"])
def test_changing_stays_beside_the_copy(hijacked, command: str) -> None:  # type: ignore[no-untyped-def]
    assert hijacked(command) == {"read-beside", "write-beside"}


def test_packing_reads_all_but_writes_only_the_archive(hijacked) -> None:  # type: ignore[no-untyped-def]
    assert hijacked("a") == {"read-home", "list-home", "read-beside", "write-beside"}


def test_day41_itself_is_not_confined(hijacked, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    hijacked("x")
    (tmp_path / "home" / "after").write_text("still allowed")


def test_every_command_with_an_archive_is_confined(
    backend: RarBackend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []
    real = landlock.confined
    monkeypatch.setattr(
        "day41.process.runner.confined", lambda *args: seen.append(True) or real(*args)
    )
    (tmp_path / "f").write_text("x")
    job = JobControl()
    backend.create(CreateOptions(tmp_path / "a.rar", [tmp_path / "f"]), lambda _: None, job)
    assert seen
    for act in (
        lambda: backend.list_archive(tmp_path / "a.rar"),
        lambda: backend.lock(tmp_path / "a.rar", None, lambda _: None, job),
    ):
        seen.clear()
        act()
        assert seen


def test_volumes_that_are_links(backend: RarBackend, tmp_path: Path) -> None:
    source, real, links = tmp_path / "big", tmp_path / "real", tmp_path / "links"
    source.write_bytes(os.urandom(250_000))
    real.mkdir()
    links.mkdir()
    job = JobControl()
    options = CreateOptions(real / "a.rar", [source], volume_bytes=100_000)
    backend.create(options, lambda _: None, job)
    for number, volume in enumerate(sorted(real.iterdir())):
        elsewhere = tmp_path / f"disk{number}"
        elsewhere.mkdir()
        shutil.move(volume, elsewhere / volume.name)
        (links / volume.name).symlink_to(elsewhere / volume.name)
    out = tmp_path / "out"
    first = min(links.iterdir())
    backend.extract(ExtractOptions(first, out), lambda _: None, job, lambda _: None)
    assert [p.read_bytes() for p in out.rglob("big")] == [source.read_bytes()]


def test_a_planted_link_opens_nothing(tmp_path: Path) -> None:
    (tmp_path / "secret").write_text("mine")
    (tmp_path / "arc").mkdir()
    (tmp_path / "arc" / "a.part2.rar").symlink_to(tmp_path / "secret")
    found = sandbox.limits(["/usr/bin/rar", "x", "--", str(tmp_path / "arc" / "a.part1.rar")])
    assert found is not None and str(tmp_path / "secret") not in found.read


def test_an_old_kernel_runs_as_before(hijacked, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(landlock, "supported", lambda: False)
    assert "read-home" in hijacked("t")
