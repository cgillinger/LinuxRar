from __future__ import annotations

import gc
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtDBus import QDBusConnection, QDBusMessage
from PySide6.QtWidgets import QApplication
from test_commands import backend, licence, opened, select, window  # noqa: F401
from test_queue import finish, powered, start_two  # noqa: F401

from day41.core.models import ErrorKind
from day41.core.operations import Report
from day41.ui import attention


@pytest.fixture
def away(monkeypatch):  # type: ignore[no-untyped-def]
    """The user is in another program, and every job counts as long."""
    monkeypatch.setattr(QApplication, "activeWindow", lambda: None)
    monkeypatch.setattr(attention, "LONG_JOB", 0.0)


def test_awake_only_while_working(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    jobs = window.jobs
    at_end: list[bool] = []
    jobs.finished.connect(lambda _: at_end.append(jobs.awake.held))
    backend.go.clear()
    select(window, "a.rar")
    window.test_action.trigger()
    assert jobs.awake.held
    jobs.toggle_pause()
    assert not jobs.awake.held
    jobs.toggle_pause()
    assert jobs.awake.held
    finish(qtbot, window, backend)
    assert at_end == [False]


def test_not_awake_while_waiting_for_an_answer(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    jobs = window.jobs
    backend.conflicts = 1
    backend.go.clear()
    select(window, "a.rar")
    window.flows.extract_now([Path(window.cwd) / "a.rar"])
    qtbot.waitUntil(lambda: jobs.overwrite_dialog is not None, timeout=5000)
    assert jobs.busy and not jobs.awake.held
    jobs.overwrite_dialog.reject()
    qtbot.waitUntil(lambda: not jobs.busy, timeout=5000)
    assert not jobs.awake.held


def test_told_once_for_a_whole_queue(qtbot, window, backend, powered, away, told) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend, "")
    finish(qtbot, window, backend)
    assert told == [("Day 41 is done", "All jobs are done.")]


def test_told_about_problems(qtbot, window, backend, away, told) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    backend.report = Report(worst=ErrorKind.CHECKSUM)
    start_two(window, backend, "")
    finish(qtbot, window, backend)
    assert told == [("Day 41 is done", "Done, with problems.")]


@pytest.mark.parametrize("why", ["short", "watched", "cancelled"])
def test_not_told(qtbot, window, backend, away, told, monkeypatch, why) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    if why == "short":
        monkeypatch.setattr(attention, "LONG_JOB", 10.0)
    if why == "watched":
        monkeypatch.setattr(QApplication, "activeWindow", lambda: window)
    backend.go.clear()
    select(window, "a.rar")
    window.test_action.trigger()
    if why == "cancelled":
        window.jobs.cancel()
    finish(qtbot, window, backend)
    assert told == []


@pytest.mark.parametrize("problems", [False, True])
def test_asked_for_a_notification(qtbot, window, backend, told, problems) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    """Also for a short job, with the window in front, and after problems; only once."""
    if problems:
        backend.report = Report(worst=ErrorKind.CHECKSUM)
    start_two(window, backend, "notify")
    finish(qtbot, window, backend)
    text = "Done, with problems." if problems else "All jobs are done."
    assert told == [("Day 41 is done", text)]
    assert window.when_done == "" and window.countdown is None


def test_asked_for_a_sound(qtbot, window, backend, told) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend, "sound")
    finish(qtbot, window, backend)
    assert told == [("sound", "")] and window.countdown is None


def test_sound_and_notification_when_away(qtbot, window, backend, away, told) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend, "sound")
    finish(qtbot, window, backend)
    assert told == [("sound", ""), ("Day 41 is done", "All jobs are done.")]


def test_nothing_asked_for_after_cancel(qtbot, window, backend, told) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    start_two(window, backend, "notify")
    window.queue.remove_button.click()
    window.jobs.cancel()
    finish(qtbot, window, backend)
    assert told == []


class FakeDesktop:
    """The buses as attention.py sees them, with only the services named."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *services: str,
        login: type | None = None,
        cookie: int = 4000000001,
    ) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.descriptors: list[weakref.ref[object]] = []
        desktop = self

        class Bus:
            BusType = QDBusConnection.BusType

            @staticmethod
            def connectToBus(*_: object) -> Bus:
                return Bus()

            @staticmethod
            def systemBus() -> Bus:
                return Bus()

            @staticmethod
            def disconnectFromBus(_: str) -> None:
                desktop.calls.append(("disconnect",))

            def isConnected(self) -> bool:
                return True

            def interface(self) -> object:
                return SimpleNamespace(
                    isServiceRegistered=lambda name: SimpleNamespace(value=lambda: name in services)
                )

            def call(self, message: QDBusMessage, *_: object) -> object:
                desktop.calls.append((message.member(), *message.arguments()))
                if message.service() == "org.freedesktop.login1" and login is not None:
                    fd = login()
                    desktop.descriptors.append(weakref.ref(fd))
                    return SimpleNamespace(
                        type=lambda: QDBusMessage.MessageType.ReplyMessage, arguments=lambda: [fd]
                    )
                return SimpleNamespace(type=lambda: QDBusMessage.MessageType.ErrorMessage)

        class Session:
            def __init__(self, *_: object) -> None:
                pass

            def isValid(self) -> bool:
                return True

            def setTimeout(self, _: int) -> None:
                pass

            def Inhibit(self, *args: object) -> int:
                desktop.calls.append(("Inhibit", *args))
                return cookie

            def Uninhibit(self, cookie: int) -> None:
                desktop.calls.append(("Uninhibit", cookie))

        monkeypatch.setattr(attention, "QDBusConnection", Bus)
        monkeypatch.setattr(attention, "QDBusInterface", Session)


def test_power_management_comes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    desktop = FakeDesktop(
        monkeypatch, "org.freedesktop.PowerManagement", "org.gnome.SessionManager"
    )
    awake = attention.Awake()
    awake.hold("why")
    assert awake.method == "power-management"
    awake.release()
    assert desktop.calls == [("Inhibit", "Day 41", "why"), ("disconnect",)]
    assert not awake.held


def test_gnome_session(monkeypatch: pytest.MonkeyPatch) -> None:
    desktop = FakeDesktop(monkeypatch, "org.gnome.SessionManager")
    awake = attention.Awake()
    awake.hold("why")
    awake.hold("why")
    assert awake.method == "session-manager"
    awake.release()
    assert desktop.calls == [
        ("Inhibit", "io.github.cgillinger.day41", 0, "why", 12),
        ("Uninhibit", 4000000001),
        ("disconnect",),
    ]
    assert not awake.held


def test_logind_as_last_resort(monkeypatch: pytest.MonkeyPatch) -> None:
    class Descriptor:
        pass

    desktop = FakeDesktop(monkeypatch, login=Descriptor)
    awake = attention.Awake()
    awake.hold("why")
    assert awake.method == "login1"
    assert ("Inhibit", "sleep:idle", "Day 41", "why", "block") in desktop.calls
    gc.collect()
    assert desktop.descriptors[0]() is not None
    awake.release()
    gc.collect()
    assert desktop.descriptors[0]() is None and not awake.held


def test_nothing_to_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeDesktop(monkeypatch)
    awake = attention.Awake()
    awake.hold("why")
    assert not awake.held and awake.method == ""
    awake.release()


def test_gnome_session_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    desktop = FakeDesktop(monkeypatch, "org.gnome.SessionManager", cookie=0)
    awake = attention.Awake()
    awake.hold("why")
    assert not awake.held
    awake.release()
    assert "Uninhibit" not in [call[0] for call in desktop.calls]
