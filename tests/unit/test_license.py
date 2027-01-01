import datetime
import os
import stat
from pathlib import Path

import pytest

from day41.backends.rar.engine import RarEngine
from day41.core.models import ArchiveError, ErrorKind
from day41.license.service import KEY_LIMIT, RarLicense, key_path

# Stands in for rar: "registered" when the key in HOME holds the word FAKE.
FAKE = """#!/bin/sh
if grep -q FAKE "$HOME/.config/rar/rarreg.key" 2>/dev/null; then
  printf 'RAR 7.30\\nRegistered to Fake Owner\\n\\nUsage:\\n'
else
  printf 'RAR 7.30\\nTrial version\\n\\nUsage:\\n'
fi
"""
START = datetime.date(2030, 1, 1)


@pytest.fixture
def fake(tmp_path: Path) -> RarEngine:
    path = tmp_path / "rar"
    path.write_text(FAKE)
    path.chmod(0o700)
    return RarEngine(path, (7, 30), can_write=True)


def service(engine: RarEngine, days: int = 0) -> RarLicense:
    return RarLicense(lambda: engine, lambda: START + datetime.timedelta(days=days))


def key(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "some.key"
    path.write_bytes(data)
    return path


def test_days_are_counted(fake: RarEngine) -> None:
    assert service(fake).state().day == 1
    assert service(fake, 39).state().day == 40
    assert service(fake, 39).state().licensed
    assert service(fake, 40).state().day == 41
    assert not service(fake, 40).state().licensed


def test_clock_set_back_and_unreadable_date(fake: RarEngine) -> None:
    service(fake).state()
    assert service(fake, -100).state().day == 1
    (Path(os.environ["XDG_STATE_HOME"]) / "day41/evaluation-start").write_bytes(b"\xff junk")
    assert service(fake, 90).state().day == 1
    assert service(fake, 91).state().day == 2


def test_registered_state_with_fake_engine_only(fake: RarEngine, tmp_path: Path) -> None:
    state = service(fake).import_key(key(tmp_path, b"FAKE key"))
    assert (state.registered, state.owner, state.day) == (True, "Fake Owner", None)
    assert state.licensed
    assert key_path().read_bytes() == b"FAKE key"
    assert stat.S_IMODE(key_path().stat().st_mode) == 0o600
    assert os.listdir(key_path().parent) == ["rarreg.key"]


def test_refused_key_leaves_the_old_one_with_fake_engine_only(
    fake: RarEngine, tmp_path: Path
) -> None:
    service(fake).import_key(key(tmp_path, b"FAKE key"))
    with pytest.raises(ArchiveError) as caught:
        service(fake).import_key(key(tmp_path, b"SECRET-CONTENT"))
    assert caught.value.kind is ErrorKind.USAGE
    assert "SECRET-CONTENT" not in str(caught.value)
    assert key_path().read_bytes() == b"FAKE key"
    assert os.listdir(key_path().parent) == ["rarreg.key"]


@pytest.mark.parametrize("data", [b"", b"x" * (KEY_LIMIT + 1)])
def test_key_size_limit(fake: RarEngine, tmp_path: Path, data: bytes) -> None:
    with pytest.raises(ArchiveError) as caught:
        service(fake).import_key(key(tmp_path, data))
    assert caught.value.kind is ErrorKind.USAGE
    assert not key_path().exists()


def test_key_that_is_a_pipe(fake: RarEngine, tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(ArchiveError):
        service(fake).import_key(tmp_path / "pipe")


def test_no_key_for_unrar(fake: RarEngine) -> None:
    unrar = RarEngine(fake.path, (7, 30), can_write=False)
    assert service(unrar).state().day is None


def test_key_that_is_a_folder_or_gone(fake: RarEngine, tmp_path: Path) -> None:
    for source in (tmp_path, tmp_path / "gone.key"):
        with pytest.raises(ArchiveError) as caught:
            service(fake).import_key(source)
        assert caught.value.kind is ErrorKind.OPEN
    assert not key_path().exists()


def test_importing_a_key_needs_rar(fake: RarEngine, tmp_path: Path) -> None:
    unrar = RarEngine(fake.path, (7, 30), can_write=False)
    with pytest.raises(ArchiveError) as caught:
        service(unrar).import_key(key(tmp_path, b"FAKE key"))
    assert caught.value.kind is ErrorKind.ENGINE_MISSING
    assert not key_path().exists()
