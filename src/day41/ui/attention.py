"""Keeps the computer awake during a job, and tells when a long one has ended."""

from __future__ import annotations

import html
import itertools
import shutil
import subprocess
from pathlib import Path

from PySide6.QtDBus import QDBus, QDBusConnection, QDBusInterface, QDBusMessage
from PySide6.QtWidgets import QApplication

_SOUND = Path("/usr/share/sounds/freedesktop/stereo/complete.oga")
LONG_JOB = 10.0  # seconds; a shorter job ends while the user still remembers it
_PM = "org.freedesktop.PowerManagement"  # KDE Plasma
_GNOME = "org.gnome.SessionManager"
_LOGIN = "org.freedesktop.login1"  # anywhere with systemd
_APP_ID = "io.github.cgillinger.day41"
_SUSPEND_AND_IDLE = 4 | 8  # gnome-session's inhibit flags
_TIMEOUT = 1000  # milliseconds, for the calls whose answer is needed
_numbers = itertools.count()


def _registered(bus: QDBusConnection, service: str) -> bool:
    return bus.isConnected() and bool(bus.interface().isServiceRegistered(service).value())


class Awake:
    """Stops the computer from going to sleep while held.

    The first of these that works is used: PowerManagement, gnome-session, logind.
    The first two only stop the desktop from sleeping by itself, not a sleep the
    user asks for; logind's "sleep" lock, the last resort, stops both. Each lock
    goes away by itself if Day 41 crashes. Where none works, nothing happens.
    """

    def __init__(self) -> None:
        self._method = ""
        self._name = ""
        self._session: QDBusInterface | None = None
        self._cookie = 0
        self._lock: object = None  # logind's file descriptor; dropping it closes it

    @property
    def held(self) -> bool:
        return bool(self._method)

    @property
    def method(self) -> str:
        """ "power-management", "session-manager", "login1", or "" when not held."""
        return self._method

    def hold(self, reason: str) -> None:
        if self._method:
            return
        # A connection of its own: closing it releases the first two locks.
        self._name = f"day41-awake-{next(_numbers)}"
        bus = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, self._name)
        if self._hold_power_management(bus, reason):
            self._method = "power-management"
        elif self._hold_session_manager(bus, reason):
            self._method = "session-manager"
        elif self._hold_login(reason):
            self._method = "login1"
        if self._method in ("", "login1"):
            self._disconnect()

    def _hold_power_management(self, bus: QDBusConnection, reason: str) -> bool:
        if not _registered(bus, _PM):
            return False
        message = QDBusMessage.createMethodCall(
            _PM, "/org/freedesktop/PowerManagement/Inhibit", f"{_PM}.Inhibit", "Inhibit"
        )
        message.setArguments(["Day 41", reason])
        bus.call(message, QDBus.CallMode.NoBlock)  # never waits for the answer
        return True

    def _hold_session_manager(self, bus: QDBusConnection, reason: str) -> bool:
        if not _registered(bus, _GNOME):
            return False
        # Not a QDBusMessage: PySide sends a Python int as signed, and gnome-session
        # wants unsigned. QDBusInterface converts to the types the service declares.
        session = QDBusInterface(_GNOME, "/org/gnome/SessionManager", _GNOME, bus)
        if not session.isValid():
            return False
        session.setTimeout(_TIMEOUT)
        cookie = session.Inhibit(_APP_ID, 0, reason, _SUSPEND_AND_IDLE)  # type: ignore[attr-defined]
        if not cookie:  # a refused call answers 0, it does not raise
            return False
        self._session, self._cookie = session, cookie
        return True

    def _hold_login(self, reason: str) -> bool:
        bus = QDBusConnection.systemBus()
        if not bus.isConnected():
            return False
        message = QDBusMessage.createMethodCall(
            _LOGIN, "/org/freedesktop/login1", f"{_LOGIN}.Manager", "Inhibit"
        )
        message.setArguments(["sleep:idle", "Day 41", reason, "block"])
        reply = bus.call(message, QDBus.CallMode.Block, _TIMEOUT)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
            return False
        self._lock = reply.arguments()[0]
        return True

    def release(self) -> None:
        if self._session is not None:
            self._session.Uninhibit(self._cookie)  # type: ignore[attr-defined]
            self._session = None
        self._lock = None
        self._disconnect()
        self._method = ""

    def _disconnect(self) -> None:
        if self._name:
            QDBusConnection.disconnectFromBus(self._name)
            self._name = ""


def _start(command: list[str]) -> bool:
    """A program of its own, so it goes on when the window closes at once."""
    quiet = subprocess.DEVNULL
    try:
        subprocess.Popen(command, stdin=quiet, stdout=quiet, stderr=quiet)  # noqa: S603
    except OSError:
        return False
    return True


def play_sound() -> None:
    player = shutil.which("pw-play") or shutil.which("paplay")
    if player is None or not _SOUND.is_file() or not _start([player, str(_SOUND)]):
        QApplication.beep()


def notify(title: str, text: str) -> None:
    program = shutil.which("notify-send")
    if program is None:
        return
    command = [program, "--app-name=Day 41", "--icon=io.github.cgillinger.day41"]
    command.append("--hint=string:desktop-entry:io.github.cgillinger.day41")
    # Desktops read the text as markup, and a name in an archive is hostile.
    command += ["--", title, html.escape(text)]
    _start(command)
