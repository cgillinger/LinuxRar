"""Scans the unpacked contents of an archive with ClamAV's ``clamscan``. No Qt here.

Blocking: call from a worker thread. Nothing is ever deleted but the private folder
that the archive was unpacked into.
"""

from __future__ import annotations

import os
import shutil
import signal
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

from day41.backends.base import ArchiveBackend
from day41.backends.shared.files import remove_tree
from day41.backends.shared.stage import stored_name
from day41.core import volumes
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    ExtractOptions,
    JobControl,
    Overwrite,
    Progress,
    ProgressCallback,
    Report,
)

PROGRAM = "clamscan"
TIMEOUT = 600.0
DATABASE = Path("/var/lib/clamav")
OLD_DAYS = 14
# Without the two alerts, clamscan calls an encrypted file inside, and a file over
# its size limits, clean.
_SWITCHES = (
    "--recursive",
    "--infected",
    "--no-summary",
    "--stdout",
    "--alert-encrypted=yes",
    "--alert-exceeds-max=yes",
)
_ENCRYPTED = "Heuristics.Encrypted."
_EXCEEDED = "Heuristics.Limits.Exceeded"
_PASSWORD_KINDS = (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD)


class Verdict(Enum):
    CLEAN = auto()
    INFECTED = auto()
    UNAVAILABLE = auto()  # there is no clamscan
    LIMIT = auto()  # not all of it was scanned: too large
    FAILED = auto()
    ENCRYPTED = auto()  # not all of it was scanned: encrypted


class Failure(Enum):
    NOT_ARCHIVE = auto()
    INCOMPLETE = auto()  # not everything in it came out
    TIMEOUT = auto()
    SCANNER = auto()  # ``detail`` is its first line of complaint
    NO_SIGNATURES = auto()  # ClamAV is installed but has no database yet


@dataclass(slots=True)
class Result:
    archive: Path
    verdict: Verdict
    # (stored path, signature name); both are untrusted.
    infected: list[tuple[str, str]] = field(default_factory=list)
    encrypted: int = 0  # files that were not scanned because they are encrypted
    encrypted_names: bool = False  # not even the list could be read
    failure: Failure | None = None
    error: ErrorKind | None = None  # of unpacking
    detail: str = ""


def find_scanner() -> str | None:
    return shutil.which(PROGRAM)


def signature_age(folder: Path = DATABASE, now: float | None = None) -> int | None:
    """Whole days since the newest file of the database changed; None if unknown."""
    try:
        with os.scandir(folder) as found:
            times = [item.stat().st_mtime for item in found if item.is_file()]
    except OSError:
        return None
    if not times:
        return None
    return max(int(((time.time() if now is None else now) - max(times)) // 86400), 0)


def run_scanner(
    program: str,
    archive: Path,
    folder: Path,
    control: JobControl,
    timeout: float = TIMEOUT,
) -> Result:
    """Scan everything below ``folder``. Raises ``CANCELLED``."""
    # A clean environment: nothing of the user's reaches the scanner.
    env = {"PATH": os.defpath, "LC_ALL": "C.UTF-8"}
    try:
        process = subprocess.Popen(  # noqa: S603 - fixed switches, our own folder
            [program, *_SWITCHES, "--", str(folder)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
    except OSError as error:
        return _failed(archive, Failure.SCANNER, error.strerror or "")
    left, last, stopped = timeout, time.monotonic(), False
    try:
        while True:
            try:
                out, err = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                pass
            now = time.monotonic()
            if not stopped:
                left -= now - last
            last = now
            if control.cancel.is_set():
                raise ArchiveError(ErrorKind.CANCELLED)
            if left <= 0:
                return _failed(archive, Failure.TIMEOUT)
            if control.paused != stopped:
                stopped = control.paused
                os.killpg(process.pid, signal.SIGSTOP if stopped else signal.SIGCONT)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
    return parse(archive, folder, process.returncode, out, err)


def _failed(archive: Path, failure: Failure, detail: str = "") -> Result:
    return Result(archive, Verdict.FAILED, failure=failure, detail=detail)


# What libclamav says when freshclam has not run yet (a fresh install, or no network).
NO_DATABASE = "No supported database files found"


def parse(archive: Path, folder: Path, code: int, out: bytes, err: bytes) -> Result:
    """The exit code decides; the lines only say where."""
    text = out.decode("utf-8", "surrogateescape")
    if code == 0:
        return Result(archive, Verdict.CLEAN)
    if code != 1:
        lines = (err.decode("utf-8", "replace") + "\n" + text).strip().splitlines()
        detail = lines[0].replace(f"{folder}/", "") if lines else f"exit {code}"
        if NO_DATABASE in detail:
            return _failed(archive, Failure.NO_SIGNATURES)
        return _failed(archive, Failure.SCANNER, detail[:500])
    prefix = f"{folder}/"
    found: list[tuple[str, str]] = []
    encrypted, exceeded = 0, False
    # A stored name may hold a line break: a record ends where "FOUND" does.
    for record in text.split(" FOUND\n")[:-1]:
        start = record.find(prefix)
        if start < 0:
            continue
        path, separator, name = record[start + len(prefix) :].rpartition(": ")
        if not separator:
            continue
        if name.startswith(_ENCRYPTED):
            encrypted += 1
        elif name.startswith(_EXCEEDED):
            exceeded = True
        else:
            found.append((path, name))
    if found or not (encrypted or exceeded):
        verdict = Verdict.INFECTED
    else:
        verdict = Verdict.LIMIT if exceeded else Verdict.ENCRYPTED
    return Result(archive, verdict, infected=found, encrypted=encrypted)


def scan_archive(
    program: str,
    backend: ArchiveBackend,
    archive: Path,
    password: str | None,
    new_folder: Callable[[], Path],
    progress: ProgressCallback,
    control: JobControl,
    name_encoding: str = "",
    timeout: float = TIMEOUT,
) -> Result:
    """Unpack all of ``archive`` into a private folder, scan it and remove it.

    Nothing is ever asked for. Raises ``CANCELLED`` only.
    """
    try:
        start = volumes.first(archive)
        if not backend.can_open(start):
            return _failed(archive, Failure.NOT_ARCHIVE)
        if name_encoding:
            listing = backend.list_archive(start, password, name_encoding=name_encoding)
        else:
            listing = backend.list_archive(start, password)
        folder = new_folder()
        try:
            return _unpack_and_scan(
                program,
                backend,
                archive,
                listing,
                start,
                password,
                folder,
                progress,
                control,
                name_encoding,
                timeout,
            )
        finally:
            remove_tree(folder)
    except ArchiveError as error:
        if error.kind is ErrorKind.CANCELLED or control.cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED) from None
        if error.kind in _PASSWORD_KINDS:
            return Result(archive, Verdict.ENCRYPTED, encrypted_names=True)
        if error.kind is ErrorKind.LIMIT:
            return Result(archive, Verdict.LIMIT)
        return Result(archive, Verdict.FAILED, error=error.kind)
    except OSError as error:
        return _failed(archive, Failure.SCANNER, error.strerror or "")


def _unpack_and_scan(
    program: str,
    backend: ArchiveBackend,
    archive: Path,
    listing: ArchiveListing,
    start: Path,
    password: str | None,
    folder: Path,
    progress: ProgressCallback,
    control: JobControl,
    name_encoding: str,
    timeout: float,
) -> Result:
    files = [e for e in listing.entries if not e.is_dir]
    plain = [e for e in files if not e.encrypted]

    def unpack(wanted: list[ArchiveEntry], target: Path) -> Report:
        options = ExtractOptions(
            start,
            target,
            None if len(wanted) == len(files) else [e.path for e in wanted],
            Overwrite.REPLACE,
            password=password,
            restore_linux_metadata=False,
            name_encoding=name_encoding,
        )
        return backend.extract(options, progress, control, lambda _: None)

    wanted = files if password is not None else plain
    target = folder / "out"
    report: Report | None = None
    if wanted:
        try:
            report = unpack(wanted, target)
        except ArchiveError as error:
            if error.kind not in _PASSWORD_KINDS or len(plain) == len(files):
                raise
        if len(wanted) != len(plain) and (report is None or report.worst in _PASSWORD_KINDS):
            # The password does not open everything: scan what needs none.
            wanted, target, report = plain, folder / "plain", None
            if plain:
                report = unpack(plain, target)
    skipped = len(files) - len(wanted)
    if report is None:
        if skipped:
            return Result(archive, Verdict.ENCRYPTED, encrypted=skipped)
        target.mkdir()
    _make_readable(target)
    progress(Progress(unknown=True))
    result = run_scanner(program, archive, target, control, timeout)
    result.encrypted += skipped
    # A link is not a file to scan. Two files under one name leave only one.
    names = [stored_name(e.path) for e in wanted if e.link_target is None]
    missing = len(set(names)) < len(names) or not all(
        os.path.lexists(target / name) for name in names
    )
    if result.verdict in (Verdict.CLEAN, Verdict.ENCRYPTED, Verdict.LIMIT):
        if missing or (report is not None and not report.ok):
            result.verdict, result.failure = Verdict.FAILED, Failure.INCOMPLETE
        elif result.verdict is Verdict.CLEAN and result.encrypted:
            result.verdict = Verdict.ENCRYPTED
    return result


def _make_readable(folder: Path) -> None:
    """A stored mode may keep even the owner out; the scanner must get in."""
    pending = [os.fspath(folder)]
    while pending:
        current = pending.pop()
        os.chmod(current, stat.S_IRWXU)
        with os.scandir(current) as found:
            for item in found:
                if item.is_dir(follow_symlinks=False):
                    pending.append(item.path)
                elif item.is_file(follow_symlinks=False):
                    os.chmod(item.path, stat.S_IRUSR | stat.S_IWUSR)
