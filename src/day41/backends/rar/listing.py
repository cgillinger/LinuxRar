"""Incremental parser for ``rar lt`` output.

Names are printed raw, so a name containing a newline can imitate fields. This
parser reports what looks wrong, but it can NOT detect every forgery: a name may
contain a complete, well-formed block. The backend therefore also requires the
names to equal the ``rar lb`` output line by line. A forged block needs a blank
line before its ``Name:``, which shows up in ``lb`` as an empty line, and no
parsed name is empty. A block forged by a link target adds a name ``lb`` lacks.
"""

from __future__ import annotations

import calendar
import dataclasses
import re
import time
from dataclasses import dataclass, field

from day41.core.models import ArchiveEntry

# Control characters are printed as \xNN, which cannot be told from a literal name.
ESCAPE = re.compile(r"\\x[0-9a-f]{2}")
_KNOWN = frozenset(
    {
        "Name",
        "Type",
        "Target",
        "Size",
        "Packed size",
        "Ratio",
        "mtime",
        "ctime",
        "atime",
        "Attributes",
        "CRC32",
        "CRC32 MAC",
        "Pack-CRC32",
        "BLAKE2",
        "BLAKE2 MAC",
        "Pack-BLAKE2",
        "Original OS",
        "Host OS",
        "Compression",
        "Flags",
        "RR%",
    }
)
_CHECKSUMS = ("CRC32", "CRC32 MAC", "Pack-CRC32", "BLAKE2", "BLAKE2 MAC", "Pack-BLAKE2")
_WARNING_LIMIT = 5


@dataclass(slots=True)
class ParsedListing:
    entries: list[ArchiveEntry] = field(default_factory=list)
    header_found: bool = False
    solid: bool = False
    locked: bool = False
    recovery_record: bool = False
    headers_encrypted: bool = False
    volume: bool = False
    has_comment: bool = False
    unknown_fields: bool = False
    warnings: list[str] = field(default_factory=list)
    # Every name in stored order, once per volume part, to compare with "lb".
    printed: list[str] = field(default_factory=list)


class ListingParser:
    """Feed decoded text in any chunking, then call ``finish``. Times must be UTC."""

    def __init__(self) -> None:
        self._result = ParsedListing()
        self._rest = ""
        self._block: dict[str, str] | None = None
        self._expect_details = False
        self._separated = False
        # Whether the last entry continues in the next volume.
        self._split = False
        self._hours: dict[str, int] = {}

    @property
    def header_found(self) -> bool:
        return self._result.header_found

    def feed(self, text: str) -> None:
        # Only "\n" ends a line; names may contain U+2028 and friends.
        lines = (self._rest + text).split("\n")
        self._rest = lines.pop()
        for line in lines:
            self._line(line)

    def finish(self) -> ParsedListing:
        if self._rest:
            self._line(self._rest)
            self._rest = ""
        self._end_block()
        return self._result

    def _warn(self, message: str) -> None:
        if len(self._result.warnings) < _WARNING_LIMIT:
            self._result.warnings.append(message)

    def _line(self, line: str) -> None:
        if not self._result.header_found:
            if line.startswith("Archive: "):
                self._result.header_found = True
                self._expect_details = True
            return
        if self._expect_details:
            self._expect_details = False
            if line.startswith("Details: "):
                self._details(line[9:])
                return
            self._warn("unexpected archive header")
        # "lt -v" repeats the header for every volume.
        if self._separated and line.startswith("Archive: "):
            self._end_block()
            self._expect_details = True
            return
        if not line:
            self._end_block()
            self._separated = True
            return
        label, separator, value = line.partition(": ")
        aligned = bool(separator) and len(label) == 12
        label = label.lstrip()
        if self._block is None:
            if aligned and label == "Name" and self._separated:
                self._block = {"Name": value}
            else:
                self._warn("unexpected line in listing")
        elif not aligned:
            self._warn("unexpected line in listing")
        elif label not in _KNOWN:
            self._result.unknown_fields = True
        elif label in self._block:
            self._warn(f"field {label} occurs twice")
            # The engine's own fields follow anything a name injected; the name comes first.
            if label != "Name":
                self._block[label] = value
        else:
            self._block[label] = value
        self._separated = False

    def _details(self, text: str) -> None:
        parts = {part.strip() for part in text.split(",")}
        result = self._result
        result.solid = "solid" in parts
        result.locked = "lock" in parts
        result.recovery_record = "recovery record" in parts
        result.headers_encrypted = "encrypted headers" in parts
        result.volume = any(part.startswith("volume") for part in parts)

    def _end_block(self) -> None:
        block, self._block = self._block, None
        if block is None:
            return
        kind = block.get("Type")
        if kind is None:
            self._warn("entry without a type")
        if kind == "Service":
            self._result.has_comment |= block["Name"] == "CMT"
            return
        name = block["Name"]
        if not name:
            self._warn("entry with an empty name")
        packed = block.get("Packed size")
        mtime = block.get("mtime")
        crc = next((block[key] for key in _CHECKSUMS if key in block), None)
        ratio = block.get("Ratio", "")
        continued, self._split = self._split, ratio.endswith(">")
        entry = ArchiveEntry(
            path=name,
            is_dir=kind == "Directory",
            size=self._number(block.get("Size", "0")),
            packed_size=None if packed is None else self._number(packed),
            mtime_ns=None if mtime is None else self._time(mtime),
            crc=crc,
            attributes=block.get("Attributes", ""),
            encrypted="encrypted" in block.get("Flags", "").split(),
            link_target=block.get("Target"),
        )
        self._result.printed.append(name)
        entries = self._result.entries
        if continued and ratio.startswith("<") and entries and entries[-1].path == name:
            # One file across volumes: the size is whole, the last part has its checksum.
            parts = (entries[-1].packed_size or 0) + (entry.packed_size or 0)
            entries[-1] = dataclasses.replace(entry, packed_size=parts)
        else:
            entries.append(entry)

    def _number(self, text: str) -> int:
        if text.isascii() and text.isdigit() and len(text) < 20:
            return int(text)
        self._warn("invalid number in listing")
        return 0

    def _time(self, text: str) -> int | None:
        """``YYYY-MM-DD HH:MM:SS,nnnnnnnnn`` in UTC."""
        try:
            hour = self._hours.get(text[:13])
            if hour is None:
                stamp = time.strptime(text[:13], "%Y-%m-%d %H")
                hour = calendar.timegm(stamp)
                self._hours[text[:13]] = hour
            seconds = hour + int(text[14:16]) * 60 + int(text[17:19])
            return seconds * 1_000_000_000 + int(text[20:29].ljust(9, "0"))
        except (ValueError, OverflowError):
            self._warn("invalid time in listing")
            return None
