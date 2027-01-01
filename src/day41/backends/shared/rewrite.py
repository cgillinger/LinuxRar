"""What an edited archive has to hold, for the formats that Day 41 rewrites itself
or through a program that does (ADR 0011). The new archive is listed and compared
with this before it replaces the old one."""

from __future__ import annotations

import os
import shutil
import stat
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from day41.core.models import ArchiveEntry, ArchiveError, ErrorKind


def below(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + "/")


def hard_link(entry: ArchiveEntry) -> str | None:
    if entry.link_target is None or entry.attributes.startswith("l"):
        return None
    return entry.link_target


def contents(entries: Iterable[ArchiveEntry]) -> Counter[tuple[object, ...]]:
    """Everything a listing says about each entry, apart from its packed size."""
    return Counter(
        (e.path, e.is_dir, e.size, e.crc, e.encrypted, e.mtime_ns, e.attributes, e.link_target)
        for e in entries
    )


def check_new_name(new: str) -> None:
    if any(part in ("", ".", "..") for part in new.split("/")) or "\0" in new:
        raise ArchiveError(ErrorKind.USAGE, f"not a usable name: {new!r}")
    try:
        new.encode()
    except UnicodeEncodeError:
        raise ArchiveError(ErrorKind.ENCODING, "the name is not valid UTF-8") from None


def after_delete(present: list[ArchiveEntry], names: list[str]) -> list[ArchiveEntry]:
    missing = set(names) - {entry.path for entry in present}
    if missing or not names:
        raise ArchiveError(ErrorKind.NO_FILES, f"not in the archive: {sorted(missing)}")
    kept = [e for e in present if not any(below(e.path, name) for name in names)]
    if not kept:
        raise ArchiveError(
            ErrorKind.USAGE, "nothing would be left; delete the archive itself instead"
        )
    return kept


def after_rename(present: list[ArchiveEntry], old: str, new: str) -> list[ArchiveEntry]:
    """Hard links follow what they lead to; symbolic links keep their text."""
    check_new_name(new)
    if not any(below(e.path, old) for e in present):
        raise ArchiveError(ErrorKind.NO_FILES, f"not in the archive: {old!r}")
    if any(below(e.path, new) for e in present) or below(new, old):
        raise ArchiveError(ErrorKind.USAGE, f"already in the archive: {new!r}")

    def moved(entry: ArchiveEntry) -> ArchiveEntry:
        if below(entry.path, old):
            entry = replace(entry, path=new + entry.path[len(old) :])
        target = hard_link(entry)
        if target is not None and below(target, old):
            entry = replace(entry, link_target=new + target[len(old) :])
        return entry

    return [moved(entry) for entry in present]


def mirror(items: list[tuple[str, str]], folder: Path, follow: bool) -> list[str]:
    """Copy (path, stored name) pairs below ``folder``, each under its stored name, for a
    program that takes names from the file system. Returns the names to hand to it.

    Copies, not hard links: a link would change the source's change time, and then
    "delete after archiving" would keep it."""
    folders: list[tuple[str, Path]] = []
    roots: list[str] = []  # folders
    names: list[str] = []  # files and links outside them
    for source, name in sorted(items, key=lambda item: item[1].split("/")):
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        info = os.stat(source) if follow else os.lstat(source)
        # A folder brings everything in it along; only what is outside one is named.
        if not any(below(name, root) for root in roots):
            if stat.S_ISDIR(info.st_mode):
                roots.append(name)
            else:
                names.append(name)
        if stat.S_ISLNK(info.st_mode):
            os.symlink(os.readlink(source), target)
            os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns), follow_symlinks=False)
        elif stat.S_ISDIR(info.st_mode):
            if follow and os.path.islink(source):  # what it leads to goes along
                shutil.copytree(os.path.realpath(source), target, dirs_exist_ok=True)
            else:
                target.mkdir(exist_ok=True)
                folders.append((source, target))
        else:
            shutil.copy2(source, target)
    for source, target in reversed(folders):  # after their contents
        shutil.copystat(source, target)
    return roots + names
