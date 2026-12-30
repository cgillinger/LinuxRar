"""Linux file properties that RAR drops: tags, access lists and holes (ADR 0007)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

MEMBER_NAME = ".day41-metadata.json"


@dataclass(frozen=True, slots=True)
class MetadataFinding:
    """Number of items that would lose something in a plain RAR archive."""

    attributes: int = 0
    access_lists: int = 0
    sparse: int = 0

    def __bool__(self) -> bool:
        return bool(self.attributes or self.access_lists or self.sparse)


def find_metadata(sources: list[Path], cancel: threading.Event) -> MetadataFinding:
    """Blocking. Unreadable items are passed over."""
    raise NotImplementedError
