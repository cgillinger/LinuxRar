"""The file manager's jobs with the real engine."""

import datetime
import subprocess
from pathlib import Path

import pytest

from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import locate
from day41.core.models import ArchiveError
from day41.license.service import RarLicense
from day41.ui.main_window import MainWindow
from day41.ui.shell import ShellJob, parse_arguments

pytestmark = pytest.mark.engine


@pytest.fixture(autouse=True)
def engine():  # type: ignore[no-untyped-def]
    try:
        found = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not found.can_write:
        pytest.skip("only unrar found; these tests need rar")
    return found


def run(qtbot, *arguments: str):  # type: ignore[no-untyped-def]
    """As the file manager would: parse, open the real window, wait for the job."""
    action, files = parse_arguments(arguments)
    window = MainWindow(RarBackend(), license_service=RarLicense())
    qtbot.addWidget(window)
    window.show()
    ShellJob(window, action, files).start()

    def settled() -> None:
        assert not window.isVisible() or window.message is not None

    qtbot.waitUntil(settled, timeout=20000)
    return window


def finish(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=20000)
    window.wait_for_jobs()


@pytest.mark.parametrize("name", ["plain", "-p-", "@list", "-räksmörgås med blanksteg"])
def test_add_extract_and_test(qtbot, tmp_path: Path, name: str) -> None:  # type: ignore[no-untyped-def]
    source = tmp_path / name
    source.mkdir()
    (source / "-x").write_bytes(b"dash")
    (source / "@y").write_bytes(b"at")
    archive = tmp_path / f"{name}.rar"

    finish(qtbot, run(qtbot, "--add-to-name", "--", str(source)))
    assert archive.is_file()

    window = run(qtbot, "--test", "--", str(archive))
    assert window.message.text() == "No errors found"
    window.message.accept()
    finish(qtbot, window)

    finish(qtbot, run(qtbot, "--extract-to-folder", "--", str(archive)))
    assert (tmp_path / name / name / "-x").read_bytes() == b"dash"

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    moved = archive.rename(elsewhere / archive.name)
    finish(qtbot, run(qtbot, "--extract-here", "--", str(moved)))
    assert (elsewhere / name / "@y").read_bytes() == b"at"


def test_extract_after_day_40(qtbot, tmp_path: Path, engine) -> None:  # type: ignore[no-untyped-def]
    """No key, evaluation over: extract and test still work, through unrar."""
    (tmp_path / "f.txt").write_bytes(b"data")
    subprocess.run(
        [str(engine.path), "a", "-ep", "-idq", "--", "a.rar", "f.txt"], cwd=tmp_path, check=True
    )
    (tmp_path / "f.txt").unlink()
    state = Path.home() / ".state" / "day41"
    state.mkdir(parents=True)
    start = datetime.date.today() - datetime.timedelta(days=100)
    (state / "evaluation-start").write_text(start.isoformat())
    finish(qtbot, run(qtbot, "--extract-here", "--", str(tmp_path / "a.rar")))
    assert (tmp_path / "f.txt").read_bytes() == b"data"
    window = run(qtbot, "--test", "--", str(tmp_path / "a.rar"))
    assert window.message.text() == "No errors found"
    window.message.accept()
    finish(qtbot, window)
