"""The user's settings. No Qt here, and never a password.

Read whenever a value is needed, since another Day 41 may have changed the file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from day41.core import jsonfile
from day41.core.formats import CREATABLE

_PATH_LIMIT = 4096
CHOICES = {
    "language": ("system", "en", "sv"),
    "viewer": ("auto", "text", "hex"),
    "format": tuple(f.name for f in CREATABLE),
    "theme": ("system", "light", "dark", "fusion"),
    "toolbar_icons": ("large", "small"),
    "toolbar_text": ("under", "icons"),
}
NUMBERS = {"level": (0, 5)}
# The commands that can be toolbar buttons.
TOOLBAR_KEYS = (
    "add",
    "extract",
    "test",
    "view",
    "delete",
    "find",
    "wizard",
    "info",
    "repair",
    "comment",
    "protect",
    "lock",
    "sfx",
    "convert",
    "scan",
    "report",
    "benchmark",
)
BOOLS = (
    "show_hidden",
    "exact_sizes",
    "folder_tree",
    "flat_view",
    "comment_pane",
    "list_view",
    "error_log",
)
# The list columns that may be hidden, in their order after Name.
COLUMNS = ("size", "packed", "type", "modified", "checksum")
FOLDERS = ("add_folder", "extract_folder")  # "": beside the files or the archive
MASKS = 100  # names never extracted
MASK_LENGTH = 255
ADDRESSES = 20  # visited folders and archives kept for the address list
ADDRESS_LENGTH = 1024  # longer ones are not kept, so the file stays within its limit

Values = dict[str, "bool | int | str | list[str]"]
DEFAULTS: Values = {
    "language": "system",
    "viewer": "auto",
    "format": "",  # the first that can be created
    "level": 3,
    "show_hidden": False,
    "folder_tree": False,
    "addresses": [],
    "exact_sizes": False,
    "add_folder": "",
    "extract_folder": "",
    "flat_view": False,
    "comment_pane": True,
    "list_view": False,
    "columns": [],  # the hidden ones, from COLUMNS
    "error_log": False,
    "skip_masks": [],  # of file names that Extract leaves out
    "theme": "system",
    "toolbar": list(TOOLBAR_KEYS[:9]),  # ADR 0003's order
    "toolbar_icons": "large",
    "toolbar_text": "under",
}


def _path(value: object, length: int) -> bool:
    if not isinstance(value, str):
        return False
    try:
        os.fsencode(value)
    except UnicodeError:
        return False
    return value.startswith("/") and "\0" not in value and len(value) <= length


def sound_mask(value: object) -> bool:
    """A mask for a bare file name."""
    if not isinstance(value, str):
        return False
    return 0 < len(value) <= MASK_LENGTH and not set(value) & {"/", "\0"}


def sound(key: str, value: object) -> bool:
    """Whether ``value`` is one that setting ``key`` can hold. False for unknown keys."""
    if key == "toolbar":
        if not isinstance(value, list) or not all(item in TOOLBAR_KEYS for item in value):
            return False
        return len(set(value)) == len(value)
    if key == "skip_masks":
        if not isinstance(value, list) or len(value) > MASKS:
            return False
        return all(sound_mask(item) for item in value)
    if key == "addresses":
        if not isinstance(value, list) or len(value) > ADDRESSES:
            return False
        return all(_path(item, ADDRESS_LENGTH) for item in value)
    if key in BOOLS:
        return type(value) is bool
    if key in NUMBERS:
        low, high = NUMBERS[key]
        return type(value) is int and low <= value <= high
    if key == "columns":
        return isinstance(value, list) and all(
            isinstance(name, str) and name in COLUMNS for name in value
        )
    if not isinstance(value, str):
        return False
    if key in FOLDERS:
        return value == "" or _path(value, _PATH_LIMIT)
    return value in CHOICES.get(key, ()) or (key == "format" and value == "")


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or jsonfile.config_file("settings.json")

    def _read(self) -> tuple[Values, bool]:
        """What is understood, and whether the file holds more than that."""
        try:
            if not self.path.is_file():
                return {}, os.path.lexists(self.path)
            content: Any = jsonfile.read(self.path)
            if not isinstance(content, dict):
                raise ValueError("not a table")
        except (OSError, ValueError, RecursionError):
            return {}, True
        found = {key: value for key, value in content.items() if sound(key, value)}
        return found, len(found) != len(content)

    def load(self) -> Values:
        """Every setting, with its default where the file has no sound value."""
        return DEFAULTS | self._read()[0]

    def save(self, changes: Values) -> None:
        """Change only these, in the file as it is now. Raises ``OSError``."""
        found, faulty = self._read()
        found.update({key: value for key, value in changes.items() if sound(key, value)})
        jsonfile.write(self.path, found, faulty)
