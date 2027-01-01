"""Day 41 in the right-click menu of GNOME's Files, loaded by nautilus-python.

The same commands as the Dolphin menus in data/servicemenus. This file runs in
Nautilus' Python, so it must not import day41 or PySide6; the little it needs from
day41 is copied here. Everything above the class at the bottom works without gi.
"""

import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import PurePosixPath

try:
    from gi.repository import GObject, Nautilus
except ImportError:
    GObject = Nautilus = None

# MimeType= in io.github.cgillinger.day41.extract.desktop. Nautilus gives one exact type
# per file, so the office, e-book and SVGZ types that KDE has to exclude never match.
ARCHIVE_TYPES = frozenset(
    f"application/{name}"
    for name in (
        "vnd.rar x-rar x-rar-compressed zip x-zip-compressed x-7z-compressed x-tar "
        "x-compressed-tar x-bzip2-compressed-tar x-bzip-compressed-tar "
        "x-bzip1-compressed-tar x-xz-compressed-tar x-zstd-compressed-tar "
        "x-lz4-compressed-tar x-lzma-compressed-tar x-lzip-compressed-tar x-tarz gzip "
        "x-gzip x-bzip2 x-bzip x-bzip1 x-xz zstd x-lz4 x-lzma x-lzip x-compress "
        "vnd.ms-cab-compressed x-arj x-lha x-lzh-compressed x-cpio x-bcpio x-sv4cpio"
    ).split()
)

# The values are the command line options, as in day41.ui.shell.Action.
EXTRACT = "extract"
EXTRACT_HERE = "extract-here"
EXTRACT_TO_FOLDER = "extract-to-folder"
TEST = "test"
ADD = "add"
ADD_TO_NAME = "add-to-name"

SWEDISH = {
    "Extract files…": "Packa upp filer…",
    "Extract Here": "Packa upp här",
    "Extract to a folder named after the archive": "Packa upp till en mapp med arkivets namn",
    'Extract to "{name}/"': 'Packa upp till "{name}/"',
    "Test archive": "Testa arkivet",
    "Add to archive…": "Lägg till i arkiv…",
    "Add to an archive named after the selection": ("Lägg till i ett arkiv med markeringens namn"),
    'Add to "{name}"': 'Lägg till i "{name}"',
}

# The suffixes of day41.core.formats.stem.
_SUFFIX = re.compile(
    r"(?:\.part\d+\.rar|\.(?:zip|7z)\.\d{3}|\.(?:"
    r"tar\.(?:gz|bz2|xz|zst|lz4|lzma|lz|z)|tgz|tbz2?|txz|tzst|tlz|taz|"
    r"rar|zip|7z|tar|cab|arj|lzh|lha|iso|cpio|deb|rpm|xar|jar|cbz|cbr|gz|bz2|xz|zst|lz4|lzma|lz|z"
    r"))$",
    re.IGNORECASE,
)


def stem(name: str) -> str:
    """The name without the suffix of any archive format. Unchanged without one."""
    return _SUFFIX.sub("", name)


def translate(text: str) -> str:
    """In Swedish when that is the language of the messages, as for a .desktop file."""
    for variable in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(variable)
        if value:
            return SWEDISH.get(text, text) if value.startswith("sv") else text
    return text


def _label(text: str, name: str = "") -> str:
    # A name that is not UTF-8 cannot be shown as it is, and "_" would mark a mnemonic.
    shown = name.encode("utf-8", "replace").decode("utf-8").replace("_", "__")
    return translate(text).replace("{name}", shown)


def _added_name(name: str, is_folder: bool) -> str:
    """The archive --add-to-name makes of one item.

    Only the one-item case of day41.ui.flows.suggested_archive, with its rule from
    day41.ui.shell that an archive is never added to itself. RAR is assumed.
    """
    target = (name if is_folder else PurePosixPath(name).stem) + ".rar"
    if target == name:
        bare = stem(target)
        target = f"{bare}_new{target[len(bare) :]}"
    return target


def items_for(
    paths_and_mimes: Sequence[tuple[str, str]], single_name: str | None
) -> list[tuple[str, str]]:
    """The menu, as (label, action). single_name is the name of the only selected item."""
    if not paths_and_mimes:
        return []
    items = []
    if all(mime in ARCHIVE_TYPES for _, mime in paths_and_mimes):
        items.append((_label("Extract files…"), EXTRACT))
        items.append((_label("Extract Here"), EXTRACT_HERE))
        if single_name is None:
            to_folder = _label("Extract to a folder named after the archive")
        else:
            to_folder = _label('Extract to "{name}/"', stem(single_name))
        items.append((to_folder, EXTRACT_TO_FOLDER))
        items.append((_label("Test archive"), TEST))
    items.append((_label("Add to archive…"), ADD))
    if single_name is None:
        items.append((_label("Add to an archive named after the selection"), ADD_TO_NAME))
    else:
        is_folder = paths_and_mimes[0][1] == "inode/directory"
        name = _added_name(single_name, is_folder)
        items.append((_label('Add to "{name}"', name), ADD_TO_NAME))
    return items


def command(action: str, paths: Sequence[str]) -> list[str]:
    # After "--" no file name is taken for an option.
    return ["day41", f"--{action}", "--", *paths]


def selection(files: Sequence) -> list[tuple[str, str]]:
    """(path, MIME type) of Nautilus.FileInfo objects; empty unless all are local."""
    found = []
    for file in files:
        if file.get_uri_scheme() != "file":
            return []
        path = file.get_location().get_path()
        if not path:
            return []
        mime = "inode/directory" if file.is_directory() else file.get_mime_type()
        found.append((path, mime))
    return found


def launch(action: str, paths: Sequence[str]) -> None:
    # No shell: the names are arguments, whatever they contain.
    subprocess.Popen(command(action, paths), start_new_session=True)  # noqa: S603


if Nautilus is not None:

    class Day41Menu(GObject.GObject, Nautilus.MenuProvider):
        def get_file_items(self, files):
            found = selection(files)
            paths = [path for path, _ in found]
            single_name = os.path.basename(paths[0]) if len(paths) == 1 else None
            entries = items_for(found, single_name)
            if not entries:
                return []
            menu = Nautilus.Menu()
            for label, action in entries:
                item = Nautilus.MenuItem(name=f"Day41::{action}", label=label)
                item.connect("activate", self._activate, action, paths)
                menu.append_item(item)
            # A "Day 41" submenu, as in Dolphin.
            top = Nautilus.MenuItem(name="Day41::menu", label="Day 41")
            top.set_submenu(menu)
            return [top]

        def _activate(self, _item, action, paths):
            launch(action, paths)
