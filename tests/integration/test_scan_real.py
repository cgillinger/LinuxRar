"""The real clamscan on the EICAR test file, which is only ever written at test time."""

import subprocess
import zipfile
from pathlib import Path

import pytest

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.core import scan
from day41.core.operations import JobControl

EICAR = r"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def _has_signatures() -> bool:
    """A fresh install has clamscan but no database until freshclam has run."""
    program = scan.find_scanner()
    if program is None:
        return False
    done = subprocess.run(
        [program, "--version"], capture_output=True, text=True, timeout=60, check=False
    )
    # "ClamAV 1.4.7/27500/Thu Jan  1 ..." with a database, "ClamAV 1.4.7" without.
    return done.returncode == 0 and done.stdout.count("/") >= 2


@pytest.mark.skipif(not _has_signatures(), reason="clamscan or its signatures are missing")
def test_eicar_in_a_zip_is_infected(tmp_path: Path) -> None:
    program = scan.find_scanner()
    assert program is not None
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as made:
        made.writestr("sub/eicar.com", EICAR)
    work = tmp_path / "work"

    def new_folder() -> Path:
        work.mkdir()
        return work

    result = scan.scan_archive(
        program, LibarchiveBackend(), archive, None, new_folder, lambda _: None, JobControl()
    )
    assert result.verdict is scan.Verdict.INFECTED, result
    assert [path for path, _ in result.infected] == ["sub/eicar.com"]
    assert not work.exists()
