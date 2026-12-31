import threading

from PySide6.QtCore import QObject
from PySide6.QtTest import QTest

from day41.ui.jobs import Background


def test_answer_for_a_closed_window_is_dropped(qapp) -> None:  # type: ignore[no-untyped-def]
    """The worker must not touch the deleted object, nor call back into it."""
    got: list[object] = []
    go = threading.Event()
    window = QObject()
    background = Background(window)
    background.run(lambda: go.wait(5), got.append)
    threads = background.threads
    window.deleteLater()
    del window
    QTest.qWait(20)
    go.set()
    for thread in threads:
        thread.join(5)
    QTest.qWait(20)
    assert got == []


def test_answers_come_in_order(qtbot) -> None:  # type: ignore[no-untyped-def]
    got: list[object] = []
    background = Background()
    for number in range(20):
        background.run(lambda n=number: n, got.append)
        background.wait(5)
    qtbot.waitUntil(lambda: len(got) == 20, timeout=5000)
    assert got == list(range(20))
