"""Compression profiles: named sets of archiving settings. No Qt here.

The file is untrusted input. Only the settings listed below are read, each with its
own type and range; passwords are not among them and are never stored. A file that
is not fully understood is copied aside before anything is written over it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from day41.core import jsonfile
from day41.core.formats import CREATABLE

NAME_LIMIT = 100
_TEXT_LIMIT = 4096

BOOLS = (
    "delete",
    "solid",
    "recovery",
    "test",
    "lock",
    "metadata",
    "encrypt_names",
    "links",
    "hard_links",
    "owner",
    "blake2",
    "identical",
    "each",
    "by_mask",
    "versions",
    "mtime",
    "ctime",
    "atime",
    "preserve",
    "newer_age",
    "older_age",
    "keep_time",
    "newest_time",
)
NUMBERS = {
    "level": (0, 5),
    "dictionary": (0, 4 * 1024 * 1024),  # KB, 0: default
    "unit": (1, 1024**3),
    "percent": (1, 1000),
    "recovery_volumes": (0, 999),
    "threads": (0, 64),
    "quick": (0, 2),
    "long_range": (0, 2),
    "mode": (1, 100),
    "paths": (1, 100),
    "version_count": (0, 9999),
    "precision": (0, 1),
    "newer_number": (1, 99999),
    "older_number": (1, 99999),
}
TEXTS = (
    "volume",
    "exclude",
    "store_only",
    "mask",
    "delete_mode",
    "format",
    "newer_unit",
    "older_unit",
)

Settings = dict[str, "bool | int | str"]


@dataclass
class Profile:
    name: str
    settings: Settings = field(default_factory=dict)


def builtin() -> list[Profile]:
    """The two uses WinRAR's help names for its predefined profiles."""
    return [
        Profile("E-mail attachment", {"level": 5, "solid": True}),
        Profile("Files backup", {"level": 3, "by_mask": True, "recovery": True}),
    ]


def default_path() -> Path:
    return jsonfile.config_file("profiles.json")


def clean_settings(raw: object) -> Settings:
    """Only the known settings with a sound value."""
    found: Settings = {}
    if not isinstance(raw, dict):
        return found
    for key, value in raw.items():
        if key in BOOLS and type(value) is bool:
            found[key] = value
        elif key in NUMBERS and type(value) is int:
            low, high = NUMBERS[key]
            if low <= value <= high:
                found[key] = value
        elif key == "format":
            if any(value == f.name for f in CREATABLE):
                found[key] = value
        elif key in TEXTS and isinstance(value, str) and len(value) <= _TEXT_LIMIT:
            found[key] = value
    return found


class ProfileStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_path()
        self.profiles: list[Profile] = builtin()
        self.default = ""
        self.faulty = False  # the file holds something we would lose by rewriting it
        self.load()

    def load(self) -> None:
        try:
            if not self.path.is_file():
                self.faulty = os.path.lexists(self.path)
                return
            content: Any = jsonfile.read(self.path)
            listed = content["profiles"]
            if not isinstance(listed, list):
                raise ValueError("not a list")
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            self.faulty = True
            return
        self.profiles = []
        for item in listed:
            name = item.get("name") if isinstance(item, dict) else None
            if not isinstance(name, str) or not 0 < len(name) <= NAME_LIMIT or self.get(name):
                self.faulty = True
                continue
            settings = clean_settings(item.get("settings"))
            self.faulty |= settings != item.get("settings")
            self.profiles.append(Profile(name, settings))
        default = content.get("default", "")
        self.default = default if isinstance(default, str) and self.get(default) else ""

    def get(self, name: str) -> Profile | None:
        return next((p for p in self.profiles if p.name == name), None)

    def add(self, name: str, settings: Settings, default: bool = False) -> None:
        """Save under this name, replacing a profile that has it."""
        new = Profile(name[:NAME_LIMIT], clean_settings(settings))
        old = self.get(new.name)
        if old is None:
            self.profiles.append(new)
        else:
            self.profiles[self.profiles.index(old)] = new
        if default:
            self.default = new.name
        elif self.default == new.name:
            self.default = ""
        self.save()

    def rename(self, old: str, new: str) -> bool:
        profile = self.get(old)
        if profile is None or not 0 < len(new) <= NAME_LIMIT or self.get(new):
            return False
        profile.name = new
        if self.default == old:
            self.default = new
        self.save()
        return True

    def delete(self, name: str) -> None:
        self.profiles = [p for p in self.profiles if p.name != name]
        if self.default == name:
            self.default = ""
        self.save()

    def set_default(self, name: str) -> None:
        self.default = name if self.get(name) else ""
        self.save()

    def save(self) -> None:
        """Atomic. Raises ``OSError``, and then the file is as it was."""
        content = {
            "default": self.default,
            "profiles": [{"name": p.name, "settings": p.settings} for p in self.profiles],
        }
        jsonfile.write(self.path, content, self.faulty)
        self.faulty = False
