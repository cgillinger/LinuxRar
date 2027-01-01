import os
import threading
from pathlib import Path

import pytest

from day41.core import scan
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import ExtractOptions, JobControl, Report


def fake_clamscan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> str:
    folder = tmp_path / "bin"
    folder.mkdir()
    program = folder / "clamscan"
    # The last argument is the folder to scan.
    program.write_text(f"#!/bin/sh\nfor last; do :; done\n{script}\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    found = scan.find_scanner()
    assert found == str(program)
    return found


class Backend:
    def __init__(self, entries: list[ArchiveEntry], locked_names: bool = False) -> None:
        self.entries, self.locked_names = entries, locked_names
        self.asked: list[list[str] | None] = []
        self.error: ErrorKind | None = None

    def can_open(self, archive: Path) -> bool:
        return archive.suffix == ".zip"

    def list_archive(self, archive: Path, password: str | None = None) -> ArchiveListing:
        if self.locked_names and password != "right":
            raise ArchiveError(ErrorKind.PASSWORD_REQUIRED)
        return ArchiveListing(archive, "ZIP", self.entries)

    def extract(self, options: ExtractOptions, progress, control, on_conflict) -> Report:  # type: ignore[no-untyped-def]
        self.asked.append(options.entries)
        if self.error is not None:
            raise ArchiveError(self.error)
        if options.password == "wrong" and options.entries is None:
            raise ArchiveError(ErrorKind.WRONG_PASSWORD)
        options.destination.mkdir()
        for entry in self.entries:
            if options.entries is None or entry.path in options.entries:
                path = options.destination / entry.path
                if path.exists():
                    path.chmod(0o600)
                path.write_bytes(b"x")
                path.chmod(0)  # a stored mode may keep even the owner out
        return Report()


def scanned(
    tmp_path: Path,
    program: str,
    backend: Backend,
    password: str | None = None,
    timeout: float = 30,
) -> scan.Result:
    work = tmp_path / "work"

    def new_folder() -> Path:
        work.mkdir()
        return work

    result = scan.scan_archive(
        program,
        backend,
        tmp_path / "a.zip",
        password,
        new_folder,  # type: ignore[arg-type]
        lambda _: None,
        JobControl(),
        timeout=timeout,
    )
    assert not work.exists()
    return result


ONE = [ArchiveEntry("a.txt")]
MIXED = [ArchiveEntry("a.txt"), ArchiveEntry("secret", encrypted=True)]


@pytest.mark.parametrize(
    ("script", "verdict"),
    [
        ("exit 0", scan.Verdict.CLEAN),
        ('echo "$last/a.txt: Eicar FOUND"; exit 1', scan.Verdict.INFECTED),
        ("echo 'no database' >&2; exit 2", scan.Verdict.FAILED),
        ('echo "$last/a.txt: Heuristics.Encrypted.Zip FOUND"; exit 1', scan.Verdict.ENCRYPTED),
        (
            'echo "$last/a.txt: Heuristics.Limits.Exceeded.MaxFileSize FOUND"; exit 1',
            scan.Verdict.LIMIT,
        ),
    ],
)
def test_states(tmp_path, monkeypatch, script: str, verdict: scan.Verdict) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, script)
    result = scanned(tmp_path, program, Backend(ONE))
    assert result.verdict is verdict
    if verdict is scan.Verdict.INFECTED:
        assert result.infected == [("a.txt", "Eicar")]
    if verdict is scan.Verdict.FAILED:
        assert result.detail == "no database"


def test_no_signatures_is_said_plainly(tmp_path: Path) -> None:
    err = b"LibClamAV Error: cli_loaddbdir: No supported database files found in /var/lib/clamav\n"
    result = scan.parse(tmp_path, Path("/s"), 2, b"", err)
    assert (result.verdict, result.failure) == (scan.Verdict.FAILED, scan.Failure.NO_SIGNATURES)
    assert result.detail == ""


def test_a_name_with_a_line_break_stays_one(tmp_path: Path) -> None:
    out = b"/s/a\nb: x: Eicar FOUND\n"
    result = scan.parse(tmp_path, Path("/s"), 1, out, b"")
    assert result.infected == [("a\nb: x", "Eicar")]


def test_timeout(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exec sleep 30")
    result = scanned(tmp_path, program, Backend(ONE), timeout=0.3)
    assert result.failure is scan.Failure.TIMEOUT


def test_cancel(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exec sleep 30")
    control = JobControl()
    threading.Timer(0.3, control.stop).start()
    with pytest.raises(ArchiveError) as raised:
        scan.run_scanner(program, tmp_path, tmp_path, control)
    assert raised.value.kind is ErrorKind.CANCELLED


def test_unpack_limit(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exit 0")
    backend = Backend(ONE)
    backend.error = ErrorKind.LIMIT
    assert scanned(tmp_path, program, backend).verdict is scan.Verdict.LIMIT


@pytest.mark.parametrize("password", [None, "wrong"])
def test_encrypted_is_never_clean(tmp_path, monkeypatch, password: str | None) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exit 0")
    backend = Backend(MIXED)
    result = scanned(tmp_path, program, backend, password)
    assert result.verdict is scan.Verdict.ENCRYPTED and result.encrypted == 1
    assert backend.asked[-1] == ["a.txt"]


def test_with_the_password_all_is_scanned(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exit 0")
    assert scanned(tmp_path, program, Backend(MIXED), "right").verdict is scan.Verdict.CLEAN


def test_encrypted_names(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exit 0")
    result = scanned(tmp_path, program, Backend(ONE, locked_names=True))
    assert result.verdict is scan.Verdict.ENCRYPTED and result.encrypted_names


def test_a_file_that_did_not_come_out_is_not_clean(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    program = fake_clamscan(tmp_path, monkeypatch, "exit 0")
    twice = [ArchiveEntry("a.txt"), ArchiveEntry("a.txt")]
    result = scanned(tmp_path, program, Backend(twice))
    assert result.failure is scan.Failure.INCOMPLETE


def test_signature_age(tmp_path: Path) -> None:
    assert scan.signature_age(tmp_path) is None
    assert scan.signature_age(tmp_path / "none") is None
    for name, days in (("main.cvd", 100), ("daily.cld", 20)):
        (tmp_path / name).write_bytes(b"x")
        os.utime(tmp_path / name, (1_000_000_000 - days * 86400,) * 2)
    assert scan.signature_age(tmp_path, now=1_000_000_000) == 20
