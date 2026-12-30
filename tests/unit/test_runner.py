import sys
import threading
import time

from day41.process.runner import run


def py(code: str) -> list[str]:
    return [sys.executable, "-I", "-c", code]


def test_all_three_pipes_filled_at_once() -> None:
    code = (
        "import sys\n"
        "sys.stdout.write('o' * 1_000_000); sys.stderr.write('e' * 1_000_000)\n"
        "sys.stdout.flush(); sys.stdout.write(str(len(sys.stdin.read())))"
    )
    result = run(py(code), stdin=b"i" * 1_000_000)
    assert result.exit_code == 0 and not result.cancelled
    assert result.stdout == b"o" * 1_000_000 + b"1000000"
    assert result.stderr == b"e" * 1_000_000


def test_callback_consumes_stdout_and_locale_is_fixed() -> None:
    chunks: list[bytes] = []
    result = run(py("import os; print(os.environ['LC_ALL'])"), on_stdout=chunks.append)
    assert b"".join(chunks) == b"C.UTF-8\n"
    assert result.stdout == b""


def test_child_ignoring_stdin() -> None:
    assert run(py("raise SystemExit(3)"), stdin=b"x" * 1_000_000).exit_code == 3


def test_cancel_escalates_to_sigkill() -> None:
    code = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print('ready', flush=True); time.sleep(30)"
    )
    cancel = threading.Event()
    start = time.monotonic()
    result = run(py(code), cancel=cancel, on_stdout=lambda _: cancel.set(), grace=0.3)
    assert result.cancelled and result.exit_code == -9
    assert time.monotonic() - start < 10


def test_cancel_while_silent() -> None:
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    result = run(py("import time; time.sleep(30)"), cancel=cancel)
    assert result.cancelled and result.exit_code == -15


def test_cancelled_before_start() -> None:
    cancel = threading.Event()
    cancel.set()
    assert run(["/nonexistent"], cancel=cancel).cancelled


def test_result_has_no_stdin() -> None:
    assert "hunter2" not in repr(run(py("pass"), stdin=b"hunter2"))
