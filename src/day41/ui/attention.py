"""Keeps the computer awake during a job, and tells when a long one has ended."""

from __future__ import annotations

import html
import itertools
import shutil
import subprocess
from pathlib import Path

from PySide6.QtDBus import QDBus, QDBusConnection, QDBusMessage
from PySide6.QtWidgets import QApplication

_SOUND = Path("/usr/share/sounds/freedesktop/stereo/complete.oga")
LONG_JOB = 10.0  # seconds; a shorter job ends while the user still remembers it
_SERVICE = "org.freedesktop.PowerManagement"
_numbers = itertools.count()


class Awake:
    """Stops the desktop from sleeping by itself, but not a sleep the user asks for.

    systemd's own "sleep" lock would stop both. The lock belongs to a connection of
    its own: closing it releases the lock, and so does a crash. Where the service is
    missing (GNOME), nothing happens.
    """

    def __init__(self) -> None:
        self._name = ""

    @property
    def held(self) -> bool:
        return bool(self._name)

    def hold(self, reason: str) -> None:
        if self._name:
            return
        self._name = f"day41-awake-{next(_numbers)}"
        message = QDBusMessage.createMethodCall(
            _SERVICE, "/org/freedesktop/PowerManagement/Inhibit", f"{_SERVICE}.Inhibit", "Inhibit"
        )
        message.setArguments(["Day 41", reason])
        bus = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, self._name)
        bus.call(message, QDBus.CallMode.NoBlock)  # never waits for the answer

    def release(self) -> None:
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
