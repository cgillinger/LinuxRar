"""What the engine may reach, by command. See ADR 0010.

An archive is hostile. If one takes over the engine through a bug, it must not
reach the user's other files.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from day41.process import runner
from day41.process.landlock import SYSTEM_PATHS, Limits

_DEVICES = ("/dev/null", "/dev/urandom")
# The user chose the files to pack, and they can be anywhere.
_PACK = {"a", "u", "f"}
# On Day 41's private copy, or on the archive that is packed.
_CHANGE = {*_PACK, "c", "d", "k", "rn"}
# These write their result to the working folder, which is a private one.
_UNPACK = {"x", "r", "rc"}


def _linked_volumes(folder: str) -> list[str]:
    """Volumes that are links to another folder. Only RAR files, or a link left by a
    hostile archive could open up anything."""
    found = []
    try:
        with os.scandir(folder) as items:
            for item in items:
                if item.is_symlink() and item.is_file():
                    with open(item.path, "rb") as stream:
                        if stream.read(4) == b"Rar!":
                            found.append(os.path.realpath(item.path))
    except OSError:
        pass  # the engine meets the same error and reports it
    return found


def limits(argv: Sequence[str], cwd: str | os.PathLike[str] | None = None) -> Limits | None:
    """None when no archive is involved: then nothing hostile is read, and the engine
    must be able to look for its license key in the whole home folder."""
    if "--" not in argv:
        return None
    command = argv[1]
    here = os.fspath(cwd) if cwd is not None else os.getcwd()
    archive = os.path.join(here, argv[argv.index("--") + 1])
    folders = [os.path.dirname(archive), os.path.dirname(os.path.realpath(archive))]
    read = [*SYSTEM_PATHS, argv[0], os.path.realpath(argv[0]), str(Path.home() / ".config" / "rar")]
    read += [os.path.realpath(Path.home() / ".config" / "rar" / "rarreg.key")]
    read += [*folders, *(arg[2:] for arg in argv if arg.startswith("-z/"))]
    write = [*_DEVICES]
    sfx = command.startswith("s")  # "s<module>" and "s-", on a private copy
    if sfx and command != "s-":
        read += [command[1:], os.path.realpath(command[1:])]
    if command in _PACK:
        read = ["/"]
    else:
        read += _linked_volumes(folders[0])
    if command in _CHANGE or command.startswith("rr") or sfx:
        write += folders
    if command in _UNPACK:
        write.append(here)
    return Limits(tuple(read), tuple(write))


def run(argv: Sequence[str], **options: Any) -> runner.RunResult:
    """``runner.run`` for the engine, confined."""
    return runner.run(argv, limits=limits(argv, options.get("cwd")), **options)
