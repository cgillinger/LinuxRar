"""License state shared by the UI and the RAR implementation. No Qt imports here."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

EVALUATION_DAYS = 40


@dataclass(frozen=True, slots=True)
class LicenseState:
    """``owner`` is what the engine prints. ``day`` counts from 1 while unregistered."""

    registered: bool
    owner: str = ""
    day: int | None = None

    @property
    def licensed(self) -> bool:
        """Registered or within the evaluation period. If not, we remind, not block."""
        return self.registered or self.day is None or self.day <= EVALUATION_DAYS


class LicenseService(Protocol):
    def state(self) -> LicenseState:
        """Blocking. Raises ``ArchiveError`` if there is no engine."""
        ...

    def import_key(self, source: Path) -> LicenseState:
        """Install a key file and ask the engine about it.

        Raises ``ArchiveError`` and restores what was there before if the engine
        does not accept the key.
        """
        ...
