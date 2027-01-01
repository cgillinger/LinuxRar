from pathlib import Path

import pytest

from day41.core import errorlog

HEX = "0123456789abcdef" * 3 + "012345"
BASE64 = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWZnaGlq"
PATH = "/home/someone/Documents/projects/archives/holiday/pictures/summer"


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "a" / "state"))
    return tmp_path / "a" / "state" / "day41" / "errors.log"


def test_a_line_in_a_private_folder(log: Path) -> None:
    errorlog.record("CHECKSUM", "extract", "a.rar", "bad\nchecksum")
    (line,) = log.read_text().splitlines()
    assert line.split(" | ")[1:] == ["CHECKSUM", "extract", "a.rar", "bad checksum"]
    assert log.parent.stat().st_mode & 0o777 == 0o700
    assert log.parent.parent.stat().st_mode & 0o777 == 0o700
    assert log.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "planted",
    [
        "rar x -pHunter2 a.rar",
        "rar a -hpHunter2 a.rar",
        "password=Hunter2",
        "Password = Hunter2 and more",
        "RarReg.key holds Hunter2",
        f"Hunter2 {HEX}",
        f"Hunter2 {BASE64}",
    ],
)
def test_planted_secrets_are_removed(log: Path, planted: str) -> None:
    errorlog.record("UNKNOWN", "test", "a.rar", planted)
    text = log.read_text()
    assert "Hunter2" not in text and HEX not in text and BASE64 not in text
    assert "[removed]" in text


def test_paths_and_names_survive(log: Path) -> None:
    errorlog.record("OPEN", "test", "my-project.rar", f"cannot open {PATH}")
    text = log.read_text()
    assert PATH in text and "my-project.rar" in text and "[removed]" not in text


def test_hostile_names_stay_on_one_line(log: Path) -> None:
    errorlog.record("OPEN", "test", "a\n2027 | FAKE\x1b[2J\udcff.rar", "x")
    assert len(log.read_bytes().splitlines()) == 1 and b"\x1b" not in log.read_bytes()


def test_the_oldest_half_goes(log: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(errorlog, "LIMIT", 1000)
    for number in range(40):
        errorlog.record("OPEN", "test", f"{number}.rar", "x")
        assert log.stat().st_size <= 1000
    lines = log.read_text().splitlines()
    assert "39.rar" in lines[-1] and " 0.rar " not in lines[0]
    assert all(line.endswith(" | x") and line.startswith("2") for line in lines)


def test_a_log_that_cannot_be_written_is_no_error(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")
    errorlog.record("OPEN", "test", "a.rar", "x", tmp_path / "file" / "errors.log")
