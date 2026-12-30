import pytest
from test_commands import backend, done, licence, opened, select, window  # noqa: F401

from day41.core.models import ErrorKind
from day41.core.operations import Report
from day41.ui.queue import COUNTDOWN


@pytest.fixture
def powered(window):  # type: ignore[no-untyped-def]  # noqa: F811
    asked: list[str] = []
    window._power = asked.append
    return asked


def start_two(window, backend, action: str = "shutdown") -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    backend.go.clear()
    select(window, "a.rar")
    window.test_action.trigger()
    combo = window.jobs.window.when_done.combo
    combo.setCurrentIndex(combo.findData(action))
    select(window, "b.rar")
    window.test_action.trigger()
    assert window.queue.list.count() == 1 and window.queue.isVisible()


def finish(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    backend.go.set()
    qtbot.waitUntil(lambda: not window.jobs.busy and not window.queue.pending, timeout=5000)


def test_queue_then_countdown_then_power(qtbot, window, backend, powered) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend)
    finish(qtbot, window, backend)
    assert [c[0] for c in backend.calls] == ["test", "test"]
    box = window.countdown
    assert box.left == COUNTDOWN == 30 and powered == []
    for _ in range(30):
        box.tick()
    qtbot.waitUntil(lambda: powered == ["shutdown"])


def test_countdown_can_be_cancelled(qtbot, window, backend, powered) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend, "sleep")
    finish(qtbot, window, backend)
    window.countdown.reject()
    assert window.countdown is None and powered == []


def test_waiting_job_can_be_cancelled(qtbot, window, backend, powered) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend, "")
    window.queue.remove_button.click()
    finish(qtbot, window, backend)
    assert len(backend.calls) == 1 and window.countdown is None


@pytest.mark.parametrize("how", ["failed", "cancelled"])
def test_never_after_a_failed_or_cancelled_job(qtbot, window, backend, powered, how) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    if how == "failed":
        backend.report = Report(worst=ErrorKind.CHECKSUM)
    start_two(window, backend)
    if how == "cancelled":
        window.jobs.cancel()
        qtbot.waitUntil(lambda: not window.queue.pending, timeout=5000)
        # The waiting job still runs, and succeeds.
    finish(qtbot, window, backend)
    assert window.countdown is None and powered == []
