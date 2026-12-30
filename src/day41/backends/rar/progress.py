"""Incremental parser for the output of ``rar a``, ``x`` and ``t``.

The engine prints a verb and a name, then overwrites a percentage of the whole job
with backspaces and ends the item with "OK". Names are hostile: they may contain
newlines that imitate any of this. What comes out of here is for display only and
must never drive a decision.
"""

from __future__ import annotations

import re

from day41.core.operations import Progress

_VERB = re.compile(r"(?:Adding|Updating|Testing|Extracting|Creating|\.\.\.) +")
_PERCENT = re.compile(r"\x08{4}[ ]{0,2}(\d{1,3})%")
_END = re.compile(r"[ ]*(?:\x08|$)|[ ]{2,}OK\b")
_HEADINGS = ("Testing archive ", "Extracting from ", "Creating archive ", "Updating archive ")
_RECOVERY = ("Adding the data recovery record", "Testing the recovery record")
_LINE_LIMIT = 16384


class ProgressParser:
    def __init__(self) -> None:
        self._line = ""
        self._current = ""
        self._total: int | None = None
        self._last: Progress | None = None
        # Names the engine reported as done, continuation lines not counted twice.
        self.done: set[str] = set()

    def feed(self, text: str) -> list[Progress]:
        updates: list[Progress] = []
        *complete, rest = (self._line + text).split("\n")
        for line in complete:
            self._read(line, updates, ended=True)
        self._line = rest[-_LINE_LIMIT:]
        self._read(self._line, updates, ended=False)
        return updates

    def _read(self, line: str, updates: list[Progress], ended: bool) -> None:
        if line.startswith(_HEADINGS):
            return
        found = _PERCENT.findall(line)
        percent = min(int(found[-1]), 100) if found else None
        if line.startswith(_RECOVERY):
            self._emit(updates, Progress("recovery record", percent, self._total))
            return
        verb = _VERB.match(line)
        if verb:
            rest = line[verb.end() :]
            end = _END.search(rest)
            # Without a delimiter the name may still be arriving.
            if not ended and "\x08" not in rest and not rest.endswith("  "):
                return
            name = rest[: end.start() if end else len(rest)].rstrip()
            if not line.startswith("..."):
                self._current = name
            if "  OK" in rest or "\x08 OK" in rest:
                self.done.add(self._current)
        if percent is not None:
            self._total = percent
        if verb or percent is not None:
            self._emit(updates, Progress(self._current, None, self._total))

    def _emit(self, updates: list[Progress], progress: Progress) -> None:
        if progress != self._last:
            self._last = progress
            updates.append(progress)
