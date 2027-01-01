"""Favorites and the archives opened lately. No Qt here: paths and names only.

Read whenever a value is needed, since another Day 41 may have changed the file.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from day41.core import jsonfile

HISTORY_LIMIT = 20
FAVORITE_LIMIT = 100
NAME_LIMIT = 200
_PATH_LIMIT = 4096

Favorite = dict[str, str]  # "name" and "path"


def _path(value: object) -> str:
    """``value`` if it can be a path on this system, else ""."""
    if not isinstance(value, str) or not value.startswith("/"):
        return ""
    if "\0" in value or len(value) > _PATH_LIMIT:
        return ""
    try:
        os.fsencode(value)
    except UnicodeError:
        return ""
    return value


def _favorite(value: object) -> Favorite | None:
    if not isinstance(value, dict):
        return None
    name, path = value.get("name"), _path(value.get("path"))
    if not isinstance(name, str) or not name or not path:
        return None
    return {"name": name[:NAME_LIMIT], "path": path}


@dataclass
class Places:
    favorites: list[Favorite] = field(default_factory=list)
    history: list[str] = field(default_factory=list)  # the most recent first


class PlacesStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or jsonfile.config_file("places.json")

    def _read(self) -> tuple[Places, bool]:
        """What is understood, and whether the file holds more than that."""
        try:
            if not self.path.is_file():
                return Places(), os.path.lexists(self.path)
            content: Any = jsonfile.read(self.path)
            if not isinstance(content, dict):
                raise ValueError("not a table")
        except (OSError, ValueError, RecursionError):
            return Places(), True
        raw_favorites = content.get("favorites", [])
        raw_history = content.get("history", [])
        faulty = bool(content.keys() - {"favorites", "history"})
        if not isinstance(raw_favorites, list):
            raw_favorites, faulty = [], True
        if not isinstance(raw_history, list):
            raw_history, faulty = [], True
        favorites = [found for value in raw_favorites if (found := _favorite(value))]
        history = list(dict.fromkeys(path for value in raw_history if (path := _path(value))))
        kept = Places(favorites[:FAVORITE_LIMIT], history[:HISTORY_LIMIT])
        faulty |= kept.favorites != raw_favorites or kept.history != raw_history
        return kept, faulty

    def load(self) -> Places:
        return self._read()[0]

    def _write(self, places: Places, faulty: bool) -> None:
        content = {"favorites": places.favorites, "history": places.history}
        # A file too large to be read again would lose everything.
        if len(json.dumps(content, indent=2)) > jsonfile.LIMIT:
            raise OSError("too large")
        jsonfile.write(self.path, content, faulty)

    def add_favorite(self, name: str, path: str) -> bool:
        """False if it cannot be kept. A path already there stays as it is.
        Raises ``OSError``."""
        places, faulty = self._read()
        if any(favorite["path"] == path for favorite in places.favorites):
            return True
        made = _favorite({"name": name, "path": path})
        if made is None or len(places.favorites) >= FAVORITE_LIMIT:
            return False
        places.favorites.append(made)
        self._write(places, faulty)
        return True

    def set_favorites(self, favorites: list[Favorite]) -> None:
        """Replace the list, as ordered by the user. Raises ``OSError``."""
        places, faulty = self._read()
        places.favorites = [found for value in favorites if (found := _favorite(value))]
        del places.favorites[FAVORITE_LIMIT:]
        self._write(places, faulty)

    def remember(self, archive: str) -> None:
        """Put ``archive`` first in the history. Raises ``OSError``."""
        places, faulty = self._read()
        if not _path(archive) or places.history[:1] == [archive]:
            return
        others = [path for path in places.history if path != archive]
        places.history = [archive, *others][:HISTORY_LIMIT]
        self._write(places, faulty)

    def clear_history(self) -> None:
        """Raises ``OSError``."""
        places, faulty = self._read()
        places.history = []
        self._write(places, faulty)
