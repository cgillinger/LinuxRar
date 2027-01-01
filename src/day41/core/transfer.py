"""Settings, profiles and favorites as one file, to carry to another computer. No Qt here.

Nothing secret leaves: none of the three stores has a field for a password, each is
read through its own cleaning, and no key file or its path is part of any of them.
An imported file is untrusted input.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from day41 import __version__
from day41.core import jsonfile
from day41.core.places import FAVORITE_LIMIT, Favorite, PlacesStore, _favorite
from day41.core.profiles import NAME_LIMIT, Profile, ProfileStore, clean_settings
from day41.core.settings import DEFAULTS, SettingsStore, Values, sound

HISTORY_KEYS = frozenset({"addresses"})

FORMAT = 1
# Room for the three stores, each of which is read up to jsonfile.LIMIT.
LIMIT = 4 * jsonfile.LIMIT


@dataclass
class Imported:
    """What a file holds that is understood. None: the section is not in it."""

    settings: Values = field(default_factory=dict)
    profiles: list[Profile] | None = None
    default_profile: str = ""
    favorites: list[Favorite] | None = None
    dropped: int = 0  # unknown keys, wrong types and unsound entries


def export_to(path: Path) -> None:
    """Raises ``OSError``, and then the file is as it was."""
    settings = SettingsStore().load()
    profiles = ProfileStore()
    content = {
        "day41": {"format": FORMAT, "version": __version__},
        # The address list is history, which stays on this computer.
        "settings": {key: settings[key] for key in DEFAULTS if key not in HISTORY_KEYS},
        "profiles": {
            "default": profiles.default,
            "profiles": [{"name": p.name, "settings": p.settings} for p in profiles.profiles],
        },
        "favorites": PlacesStore().load().favorites,
    }
    # What could not be imported again is not written.
    if len(json.dumps(content, indent=2)) > LIMIT:
        raise OSError("too large")
    jsonfile.write(path, content, False)


def read(path: Path) -> Imported:
    """Raises ``OSError``, or ``ValueError`` if it is not an export of Day 41."""
    if not path.is_file():  # a pipe or a device could block or never end
        raise OSError("not a file")
    try:
        content: Any = jsonfile.read(path, LIMIT)
    except RecursionError:
        raise ValueError("nested too deeply") from None
    header = content.get("day41") if isinstance(content, dict) else None
    if not isinstance(header, dict) or type(header.get("format")) is not int:
        raise ValueError("not an export of Day 41")
    if header["format"] != FORMAT:
        raise ValueError("unknown format")
    found = Imported()
    found.dropped = len(content.keys() - {"day41", "settings", "profiles", "favorites"})
    if "settings" in content:
        _settings(content["settings"], found)
    if "profiles" in content:
        _profiles(content["profiles"], found)
    if "favorites" in content:
        _favorites(content["favorites"], found)
    return found


def _too_large(content: object) -> bool:
    return len(json.dumps(content, indent=2)) > jsonfile.LIMIT


def _settings(raw: object, found: Imported) -> None:
    if not isinstance(raw, dict):
        found.dropped += 1
        return
    found.settings = {key: value for key, value in raw.items() if sound(key, value)}
    found.dropped += len(raw) - len(found.settings)


def _profiles(raw: object, found: Imported) -> None:
    listed = raw.get("profiles") if isinstance(raw, dict) else None
    if not isinstance(raw, dict) or not isinstance(listed, list):
        found.dropped += 1
        return
    found.dropped += len(raw.keys() - {"default", "profiles"})
    made: dict[str, Profile] = {}
    for item in listed:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not 0 < len(name) <= NAME_LIMIT or name in made:
            found.dropped += 1
            continue
        settings = item.get("settings")
        clean = clean_settings(settings)
        if isinstance(settings, dict):
            found.dropped += len(settings) - len(clean)
        else:
            found.dropped += 1
        found.dropped += len(item.keys() - {"name", "settings"})
        made[name] = Profile(name, clean)
    # A store larger than this could not be read at the next start.
    stored = [{"name": p.name, "settings": p.settings} for p in made.values()]
    if _too_large({"default": raw.get("default", ""), "profiles": stored}):
        found.dropped += len(made)
        return
    found.profiles = list(made.values())
    default = raw.get("default", "")
    if isinstance(default, str) and default in made:
        found.default_profile = default
    elif default != "":
        found.dropped += 1


def _favorites(raw: object, found: Imported) -> None:
    if not isinstance(raw, list):
        found.dropped += 1
        return
    made = [favorite for value in raw if (favorite := _favorite(value))][:FAVORITE_LIMIT]
    if _too_large({"favorites": made, "history": PlacesStore().load().history}):
        found.dropped += len(raw)
        return
    found.favorites = made
    found.dropped += len(raw) - len(made)


def apply(found: Imported) -> None:
    """Replace what is stored with what the file holds. A setting that the file does
    not have keeps its value; profiles and favorites are replaced as whole lists;
    the history of opened archives is untouched. Raises ``OSError``."""
    if found.settings:
        SettingsStore().save(found.settings)
    if found.profiles is not None:
        store = ProfileStore()
        store.profiles, store.default = found.profiles, found.default_profile
        store.save()
    if found.favorites is not None:
        PlacesStore().set_favorites(found.favorites)
