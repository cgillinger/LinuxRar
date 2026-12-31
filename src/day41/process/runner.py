"""Run a child process from a worker thread. No shell, cancellable, deadlock-free."""

from __future__ import annotations

import atexit
import os
import selectors
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import IO

from day41.core.operations import JobControl
from day41.process.landlock import Limits, confined

_CHUNK = 65536
_POLL = 0.05
# How long to keep reading after the child exited, if something still holds its pipes.
_DRAIN = 1.0


@dataclass(frozen=True, slots=True)
class RunResult:
    """``stdout`` is empty when ``on_stdout`` consumed it. stdin is never stored."""

    exit_code: int
    stdout: bytes
    stderr: bytes
    cancelled: bool


def _signal_group(proc: subprocess.Popen[bytes], sig: signal.Signals) -> None:
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass


# Children stopped by a pause. A stopped child must never outlive us.
_paused: set[subprocess.Popen[bytes]] = set()


@atexit.register
def _end_paused() -> None:
    for proc in list(_paused):
        _signal_group(proc, signal.SIGKILL)


def _follow_pause(proc: subprocess.Popen[bytes], control: JobControl | None) -> None:
    if control is None or proc.poll() is not None:
        return
    want = control.paused and not control.cancel.is_set()
    if want and proc not in _paused:
        _paused.add(proc)
        _signal_group(proc, signal.SIGSTOP)
    elif not want and proc in _paused:
        _signal_group(proc, signal.SIGCONT)
        _paused.discard(proc)


def _terminate(proc: subprocess.Popen[bytes]) -> None:
    _signal_group(proc, signal.SIGTERM)
    # A stopped process cannot act on SIGTERM before it is continued.
    _signal_group(proc, signal.SIGCONT)
    _paused.discard(proc)


def run(
    argv: Sequence[str],
    *,
    stdin: bytes | None = None,
    cancel: threading.Event | None = None,
    on_stdout: Callable[[bytes], None] | None = None,
    env: Mapping[str, str] | None = None,
    grace: float = 3.0,
    cwd: str | os.PathLike[str] | None = None,
    control: JobControl | None = None,
    limits: Limits | None = None,
) -> RunResult:
    """Run ``argv`` to completion. ``env`` adds to the inherited environment.

    ``control`` cancels and pauses the whole process group; it replaces ``cancel``.
    ``limits`` is all that the process may reach.
    """
    if control is not None:
        cancel = control.cancel
    if cancel is not None and cancel.is_set():
        return RunResult(-signal.SIGTERM, b"", b"", True)

    def start() -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 - argument list, no shell
            list(argv),
            stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            cwd=cwd,
            env={**os.environ, **(env or {}), "LC_ALL": "C.UTF-8"},
        )

    proc = start() if limits is None else confined(start, limits)
    out: list[bytes] = []
    err: list[bytes] = []
    cancelled = False
    kill_at: float | None = None
    drain_until: float | None = None
    pending = memoryview(stdin or b"")
    try:
        with selectors.DefaultSelector() as sel:
            assert proc.stdout is not None and proc.stderr is not None  # noqa: S101 - for mypy
            sel.register(proc.stdout, selectors.EVENT_READ, out)
            sel.register(proc.stderr, selectors.EVENT_READ, err)
            if proc.stdin is not None:
                os.set_blocking(proc.stdin.fileno(), False)
                sel.register(proc.stdin, selectors.EVENT_WRITE)
            while sel.get_map():
                now = time.monotonic()
                if not cancelled and cancel is not None and cancel.is_set():
                    if proc.poll() is None:
                        cancelled = True
                        _terminate(proc)
                        kill_at = now + grace
                _follow_pause(proc, control)
                if kill_at is not None and now >= kill_at:
                    _signal_group(proc, signal.SIGKILL)
                    kill_at = None
                if proc.poll() is not None:
                    drain_until = drain_until or now + _DRAIN
                    if now >= drain_until:
                        break
                for key, _events in sel.select(_POLL):
                    pipe: IO[bytes] = key.fileobj  # type: ignore[assignment]
                    if key.data is None:
                        try:
                            pending = pending[os.write(pipe.fileno(), pending[:_CHUNK]) :]
                        except BrokenPipeError:
                            pending = pending[:0]
                        if not pending:
                            sel.unregister(pipe)
                            pipe.close()
                        continue
                    chunk = os.read(pipe.fileno(), _CHUNK)
                    if not chunk:
                        sel.unregister(pipe)
                    elif key.data is out and on_stdout is not None:
                        on_stdout(chunk)
                    else:
                        key.data.append(chunk)
        while proc.poll() is None:
            # Pipes are closed but the child lives on; cancellation must still work.
            if not cancelled and cancel is not None and cancel.is_set():
                cancelled = True
                _terminate(proc)
                kill_at = time.monotonic() + grace
            _follow_pause(proc, control)
            if kill_at is not None and time.monotonic() >= kill_at:
                _signal_group(proc, signal.SIGKILL)
                kill_at = None
            time.sleep(_POLL)
    finally:
        if proc.poll() is None:
            _signal_group(proc, signal.SIGKILL)
            proc.wait()
        _paused.discard(proc)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()
    return RunResult(proc.returncode, b"".join(out), b"".join(err), cancelled)
