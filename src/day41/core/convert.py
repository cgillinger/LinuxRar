"""What Convert archives is asked for, what it did, and what the result is called.

No Qt here.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path

from day41.core.formats import Format, stem

RECOVERY_PERCENT = 3  # as the Add dialog suggests


@dataclass(frozen=True, slots=True)
class ConvertOptions:
    target: Format
    level: int = 3  # as ``CreateOptions.level``
    solid: bool = False
    recovery: bool = False
    folder: Path | None = None  # None: beside each source
    trash_original: bool = False


@dataclass(slots=True)
class Converted:
    """One archive that was converted."""

    source: Path
    target: Path
    size_before: int  # all volumes
    size_after: int
    trashed: bool = False
    kept: bool = False  # the trash was asked for, but the original is still there
    comment_dropped: bool = False
    metadata_dropped: bool = False
    unencrypted: bool = False  # the source was encrypted; the new archive is not
    problems: list[str] = field(default_factory=list)  # then the original is kept

    @property
    def lossy(self) -> bool:
        """Something was not carried over, so the original is not moved away."""
        return self.comment_dropped or self.metadata_dropped or self.unencrypted


def names(source: Path, target: Format) -> Iterator[str]:
    """The names to try for the new archive: the same stem, then "(1)", "(2)" and so on,
    as the clipboard numbers a name that is taken."""
    base = stem(source.name)
    if not base.strip("."):
        base = source.name
    yield f"{base}{target.suffix}"
    for number in count(1):
        yield f"{base}({number}){target.suffix}"
