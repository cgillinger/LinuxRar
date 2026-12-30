"""Sleep and shut down, through systemd as an ordinary user. No root."""

from __future__ import annotations

import subprocess

COMMANDS = {
    "sleep": ["systemctl", "suspend"],
    "shutdown": ["systemctl", "poweroff"],
}


def run_power(action: str) -> None:
    """Blocking. Raises if the system refuses."""
    subprocess.run(COMMANDS[action], check=True, capture_output=True, timeout=30)  # noqa: S603
