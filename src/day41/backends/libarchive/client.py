"""Start the worker, confined, and read its answers."""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import JobControl, Progress, ProgressCallback, Report
from day41.process.landlock import Limits
from day41.process.runner import run

_WORKER = str(Path(__file__).with_name("worker.py"))
SYSTEM = ("/usr", "/lib", "/lib64", "/bin", "/etc", "/nix")
DEVICES = ("/dev/null", "/dev/urandom")
_PROBLEM_LIMIT = 50


@dataclass(slots=True)
class Answer:
    entries: list[list[Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    worst: ErrorKind | None = None
    end: dict[str, Any] = field(default_factory=dict)

    def report(self) -> Report:
        return Report(self.end.get("done", 0), 0, self.problems, self.worst)


def check_password(password: str | None) -> None:
    if password and any(char in password for char in "\n\r\0"):
        raise ArchiveError(ErrorKind.USAGE, "the password contains a newline or NUL")
    try:
        (password or "").encode()
    except UnicodeEncodeError:
        # "from None": the original exception carries the password.
        raise ArchiveError(ErrorKind.USAGE, "the password is not valid text") from None


def reading(archive: str | Path) -> tuple[str, ...]:
    """What may be read to open one archive: it and nothing beside it."""
    return (*SYSTEM, os.fspath(archive), os.path.realpath(archive))


def ask(
    request: dict[str, Any],
    read: Sequence[str],
    write: Sequence[str] = (),
    *,
    cwd: str | Path | None = None,
    progress: ProgressCallback = lambda _: None,
    control: JobControl | None = None,
    cancel: threading.Event | None = None,
) -> Answer:
    """Blocking. Raises ``ArchiveError`` if the job as a whole failed."""
    check_password(request.get("password"))
    answer = Answer()
    failed: list[str] = []
    rest = b""

    def take(line: bytes) -> None:
        for key, value in json.loads(line).items():
            if key == "e":
                answer.entries.append(value)
            elif key == "p":
                progress(Progress(value[1], None, value[0]))
            elif key == "x":
                if len(answer.problems) < _PROBLEM_LIMIT:
                    answer.problems.append(value[1])
                answer.worst = answer.worst or ErrorKind[value[0]]
            elif key == "end":
                answer.end = value
            else:
                failed[:] = value

    def on_stdout(data: bytes) -> None:
        nonlocal rest
        *lines, rest = (rest + data).split(b"\n") if b"\n" in data else (rest + data,)
        for line in lines:
            take(line)

    limits = Limits((*read, _WORKER, sys.prefix, sys.base_prefix), (*write, *DEVICES))
    argv = [sys.executable, "-I", "-S", _WORKER]
    try:
        result = run(
            argv,
            stdin=json.dumps(request).encode(),
            cwd=cwd or "/",
            control=control,
            cancel=cancel,
            on_stdout=on_stdout,
            limits=limits,
        )
    except OSError as error:
        raise ArchiveError(ErrorKind.TOOL_MISSING, str(error.strerror)) from error
    if result.cancelled:
        raise ArchiveError(ErrorKind.CANCELLED)
    if failed:
        raise ArchiveError(ErrorKind[failed[0]], failed[1])
    if result.exit_code != 0 or not answer.end:
        # It crashed. An archive that does that to libarchive is not a sound one.
        crash = result.exit_code < 0 and result.exit_code != -signal.SIGKILL
        kind = ErrorKind.BAD_ARCHIVE if crash else ErrorKind.UNKNOWN
        raise ArchiveError(kind, "the reader ended unexpectedly", result.exit_code)
    return answer
