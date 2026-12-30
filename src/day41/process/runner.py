"""Run a child process from a worker thread. No shell, cancellable, deadlock-free."""

from __future__ import annotations

import os
import selectors
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import IO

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


def run(
    argv: Sequence[str],
    *,
    stdin: bytes | None = None,
    cancel: threading.Event | None = None,
    on_stdout: Callable[[bytes], None] | None = None,
    env: Mapping[str, str] | None = None,
    grace: float = 3.0,
) -> RunResult:
    """Run ``argv`` to completion. ``env`` adds to the inherited environment."""
    if cancel is not None and cancel.is_set():
        return RunResult(-signal.SIGTERM, b"", b"", True)
    proc = subprocess.Popen(  # noqa: S603 - argument list, no shell
        list(argv),
        stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={**os.environ, **(env or {}), "LC_ALL": "C.UTF-8"},
    )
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
                        _signal_group(proc, signal.SIGTERM)
                        kill_at = now + grace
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
                _signal_group(proc, signal.SIGTERM)
                kill_at = time.monotonic() + grace
            if kill_at is not None and time.monotonic() >= kill_at:
                _signal_group(proc, signal.SIGKILL)
                kill_at = None
            time.sleep(_POLL)
    finally:
        if proc.poll() is None:
            _signal_group(proc, signal.SIGKILL)
            proc.wait()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()
    return RunResult(proc.returncode, b"".join(out), b"".join(err), cancelled)
