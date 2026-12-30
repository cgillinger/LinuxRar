"""Staged extraction (ADR 0005).

The engine extracts into a private folder inside the destination. Only then is it
compared with what exists: first every conflict is decided, then files and folders
are moved, then links, then folder times. Nothing below the destination is ever
reached through a symbolic link.
"""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.files import remove_tree, rename_new
from day41.backends.rar.job import run_engine
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    Conflict,
    ConflictCallback,
    ExtractOptions,
    JobControl,
    Overwrite,
    ProgressCallback,
    Report,
)

# Per-item trouble: what could be extracted is still delivered.
_DELIVERED = frozenset({0, 1, 3, 9})
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def free_space(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def stored_name(path: str) -> str:
    """Where the engine puts a stored name: it drops everything up to the last ".."."""
    parts = path.split("/")
    if ".." in parts:
        parts = parts[len(parts) - parts[::-1].index("..") :]
    return "/".join(part for part in parts if part not in ("", "."))


def _arguments(entries: list[str]) -> list[str]:
    """Names to hand to the engine. Empty means: extract all and filter afterwards.

    The engine reads * and ? as wildcards, and a trailing slash as the destination.
    Filtering the staging folder is what decides; this only saves work.
    """
    names = [entry.rstrip("/") for entry in entries]
    plain = all(
        name.isprintable() and not set(name) & set("*?\\") and name == stored_name(name)
        for name in names
    )
    size = sum(len(os.fsencode(name)) + 9 for name in names if name.isprintable())
    return names if plain and all(names) and size < 100_000 else []


@dataclass(slots=True)
class _Item:
    parts: tuple[str, ...]  # in the staging folder
    target: tuple[str, ...]  # below the destination
    info: os.stat_result
    replace: bool = False
    create: bool = True
    children: list[_Item] = field(default_factory=list)


class _Planner:
    """Decides everything before anything in the destination is touched."""

    def __init__(
        self,
        stage: Path,
        destination: Path,
        options: ExtractOptions,
        on_conflict: ConflictCallback,
        outcome: Report,
    ) -> None:
        self.stage = stage
        self.destination = destination
        self.wanted = (
            None if options.entries is None else {stored_name(entry) for entry in options.entries}
        )
        self.policy = options.overwrite
        self.on_conflict = on_conflict
        self.outcome = outcome
        self.taken: set[tuple[str, ...]] = set()

    def plan(
        self, parts: tuple[str, ...], target: tuple[str, ...], fresh: bool, chosen: bool
    ) -> list[_Item]:
        folder = self.stage.joinpath(*parts)
        # The engine restored the stored mode, which may forbid moving the contents.
        os.chmod(folder, stat.S_IMODE(os.lstat(folder).st_mode) | stat.S_IRWXU)
        items = []
        for name in sorted(os.listdir(folder)):
            here = (*parts, name)
            info = os.lstat(self.stage.joinpath(*here))
            is_dir = stat.S_ISDIR(info.st_mode)
            path = "/".join(here)
            selected = chosen or self.wanted is None or path in self.wanted
            if not selected and not (
                is_dir and any(w.startswith(path + "/") for w in self.wanted or ())
            ):
                continue
            item = self._place(_Item(here, (*target, name), info), is_dir, fresh)
            if item is None:
                continue
            if is_dir:
                item.children = self.plan(here, item.target, item.create, selected)
            items.append(item)
        return items

    def _place(self, item: _Item, is_dir: bool, fresh: bool) -> _Item | None:
        if fresh:
            return item
        path = self.destination.joinpath(*item.target)
        try:
            old = os.lstat(path)
        except FileNotFoundError:
            return item
        if is_dir and stat.S_ISDIR(old.st_mode):
            item.create = False
            return item
        if is_dir and stat.S_ISLNK(old.st_mode) and path.is_dir():
            # The user's own link to a folder: neither followed nor destroyed.
            self.outcome.problems.append(f"a linked folder is in the way, left as it is: {path}")
            self.outcome.worst = self.outcome.worst or ErrorKind.CREATE
            self.outcome.files_skipped += 1
            return None
        action = self.policy
        if action is Overwrite.ASK:
            decision = self.on_conflict(
                Conflict(
                    path, old.st_size, old.st_mtime_ns, item.info.st_size, item.info.st_mtime_ns
                )
            )
            if decision is None:
                raise ArchiveError(ErrorKind.CANCELLED)
            action = decision.action
            if decision.apply_to_all:
                self.policy = action
        if action is Overwrite.RENAME:
            item.target = (*item.target[:-1], self._free_name(path, item.target))
            return item
        if action is Overwrite.REPLACE:
            if not stat.S_ISDIR(old.st_mode):
                item.replace = True
                return item
            self.outcome.problems.append(f"a folder is in the way, not replaced: {path}")
            self.outcome.worst = ErrorKind.CREATE
        self.outcome.files_skipped += 1
        return None

    def _free_name(self, path: Path, target: tuple[str, ...]) -> str:
        stem, suffix = os.path.splitext(path.name)
        number = 1
        while True:
            name = f"{stem}({number}){suffix}"
            key = (*target[:-1], name)
            if key not in self.taken and not os.path.lexists(path.with_name(name)):
                self.taken.add(key)
                return name
            number += 1


class _Mover:
    def __init__(self, stage: Path, destination: Path, outcome: Report) -> None:
        self.stage = stage
        self.destination = destination
        self.outcome = outcome
        self.links: list[_Item] = []
        self.folders: list[_Item] = []

    def _open(self, target: tuple[str, ...]) -> int:
        """The destination folder, reached without following any link below the root."""
        fd = os.open(self.destination, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for name in target:
                inner = os.open(name, _DIR_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = inner
        except OSError:
            os.close(fd)
            raise
        return fd

    def _problem(self, message: str) -> None:
        self.outcome.problems.append(message)
        self.outcome.worst = self.outcome.worst or ErrorKind.CREATE
        self.outcome.files_skipped += 1

    def move(self, items: list[_Item]) -> None:
        for item in items:
            if stat.S_ISLNK(item.info.st_mode):
                self.links.append(item)
            else:
                self._guard(item, self._move_one)

    def finish(self) -> None:
        for item in self.links:
            self._guard(item, self._move_link)
        # A link can only be judged once every link is in place.
        root = os.path.realpath(self.destination)
        for item in self.links:
            path = self.destination.joinpath(*item.target)
            if os.path.islink(path) and not _within(os.path.realpath(path), root):
                os.unlink(path)
                self.outcome.files_done -= 1
                self._problem(f"refused a link that leaves the destination: {path}")
        for item in reversed(self.folders):
            self._guard(item, self._restore)

    def _guard(self, item: _Item, step: Callable[[_Item, int], None]) -> None:
        try:
            fd = self._open(item.target[:-1])
            try:
                step(item, fd)
            finally:
                os.close(fd)
        except OSError as error:
            self._problem(f"{error.strerror}: {'/'.join(item.target)}")

    def _move_one(self, item: _Item, fd: int) -> None:
        if not stat.S_ISDIR(item.info.st_mode):
            self._rename(item, fd)
            return
        if item.create:
            if item.replace:
                os.unlink(item.target[-1], dir_fd=fd)
            os.mkdir(item.target[-1], 0o700, dir_fd=fd)
            self.folders.append(item)
        self.move(item.children)

    def _move_link(self, item: _Item, fd: int) -> None:
        source = os.readlink(self.stage.joinpath(*item.parts))
        lexical = os.path.normpath(os.path.join(*item.parts[:-1], source))
        if os.path.isabs(source) or lexical == ".." or lexical.startswith("../"):
            self._problem(f"refused a link that leaves the destination: {'/'.join(item.parts)}")
            return
        self._rename(item, fd)

    def _rename(self, item: _Item, fd: int) -> None:
        source = self.stage.joinpath(*item.parts)
        if item.replace:
            os.replace(source, item.target[-1], dst_dir_fd=fd)
        else:
            # Something that appeared since the plan is kept: this raises.
            rename_new(source, item.target[-1], dst_dir_fd=fd)
        self.outcome.files_done += 1

    def _restore(self, item: _Item, fd: int) -> None:
        inner = os.open(item.target[-1], _DIR_FLAGS, dir_fd=fd)
        try:
            os.utime(inner, ns=(item.info.st_atime_ns, item.info.st_mtime_ns))
            os.fchmod(inner, stat.S_IMODE(item.info.st_mode) & 0o777)
        finally:
            os.close(inner)


def _within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def extract(
    engine: RarEngine,
    archive: Path,
    options: ExtractOptions,
    progress: ProgressCallback,
    control: JobControl,
    on_conflict: ConflictCallback,
    free: Callable[[Path], int] = free_space,
) -> Report:
    secret = check_password(options.password)
    destination = Path(os.path.abspath(options.destination))
    try:
        destination.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".day41-", dir=destination))
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {destination}") from error
    try:
        argv = [str(engine.path), "x", "-cfg-", "-idc", "-c-", "-o+"]
        argv.append(f"-limd{max(free(stage), 1)}b")
        if options.keep_broken:
            argv.append("-kb")
        argv.append("-p" if secret else "-p-")
        names = [] if options.entries is None else _arguments(options.entries)
        argv += ["-@", "--", str(archive), *names]
        result, _ = run_engine(argv, secret, stage, progress, control)
        if result.cancelled or result.exit_code not in _DELIVERED:
            raise failure(result, secret)
        outcome = report(result, secret)
        planner = _Planner(stage, destination, options, on_conflict, outcome)
        try:
            items = planner.plan((), (), False, False)
            if control.cancel.is_set():
                raise ArchiveError(ErrorKind.CANCELLED)
            mover = _Mover(stage, destination, outcome)
            mover.move(items)
            mover.finish()
        except OSError as error:
            raise ArchiveError(ErrorKind.WRITE, f"{error.strerror}: {error.filename}") from error
        return outcome
    finally:
        remove_tree(stage)
