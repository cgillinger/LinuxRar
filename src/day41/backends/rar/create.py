"""Create and update archives."""

from __future__ import annotations

import os
import re
import stat
import tempfile
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path

from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.files import remove_tree, rename_new
from day41.backends.rar.job import run_engine
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import CreateOptions, JobControl, ProgressCallback, Report, UpdateMode

_COMMANDS = {UpdateMode.ADD_REPLACE: "a", UpdateMode.ADD_UPDATE: "u", UpdateMode.FRESHEN: "f"}
_GIB = 1024**3
# The engine finished and the archive is usable; trouble is with single files.
_KEPT = frozenset({0, 1, 6})


def memory_need(dictionary: int) -> int:
    """The manual's rough figures: 7 times the dictionary at 1 GB, 1.5 times at 64 GB."""
    share = min(max((dictionary - _GIB) / (63 * _GIB), 0.0), 1.0)
    return int(dictionary * (7.0 - 5.5 * share))


def available_memory() -> int | None:
    try:
        text = Path("/proc/meminfo").read_text()
    except OSError:
        return None
    found = re.search(r"^MemAvailable:\s+(\d+) kB", text, re.MULTILINE)
    return int(found[1]) * 1024 if found else None


def _walk(source: str) -> Iterator[str]:
    yield source
    if stat.S_ISDIR(os.lstat(source).st_mode):
        with os.scandir(source) as found:
            for item in found:
                yield from _walk(item.path)


def _check_name(path: str) -> None:
    """The engine leaves such items out and still reports success."""
    shown = path.encode("utf-8", "backslashreplace").decode()
    try:
        path.encode()
    except UnicodeEncodeError:
        raise ArchiveError(ErrorKind.OPEN, f"the name is not valid UTF-8: {shown}") from None
    mode = os.lstat(path).st_mode
    if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
        raise ArchiveError(ErrorKind.OPEN, f"not a file, folder or link: {shown}")


def _check_wildcard(base: str, name: str) -> None:
    """rar expands * and ? in names and has no way to escape them."""
    folder = base
    for part in name.split(os.sep):
        if "*" in part or "?" in part:
            pattern = part.replace("[", "[[]")
            with os.scandir(folder) as found:
                matches = [item.name for item in found if fnmatchcase(item.name, pattern)]
            if matches != [part]:
                raise ArchiveError(
                    ErrorKind.USAGE,
                    f"{part!r} would also match other names; add its folder or rename it",
                )
        folder = os.path.join(folder, part)


def _sources(options: CreateOptions) -> tuple[str, list[str]]:
    """The common parent folder and the names relative to it."""
    if not options.sources:
        raise ArchiveError(ErrorKind.NO_FILES, "nothing to add")
    archive = os.path.realpath(options.archive)
    paths = list(dict.fromkeys(os.path.abspath(source) for source in options.sources))
    try:
        for path in paths:
            if path == os.sep:
                raise ArchiveError(ErrorKind.USAGE, "the whole file system cannot be a source")
            for item in _walk(path):
                _check_name(item)
            if not os.path.islink(path) and os.path.realpath(path) == archive:
                raise ArchiveError(ErrorKind.USAGE, "the archive cannot be added to itself")
        base = os.path.commonpath([os.path.dirname(path) for path in paths])
        names = [os.path.relpath(path, base) for path in paths]
        for name in names:
            _check_wildcard(base, name)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename!r}") from error
    return base, names


def _switches(options: CreateOptions, secret: bytes | None) -> list[str]:
    if not 0 <= options.level <= 5:
        raise ArchiveError(ErrorKind.USAGE, "the compression level must be 0 to 5")
    switches = ["-cfg-", "-idc", "-c-", "-ol", f"-m{options.level}"]
    if options.dictionary_bytes is not None:
        need, free = memory_need(options.dictionary_bytes), available_memory()
        if free is not None and need > free:
            raise ArchiveError(
                ErrorKind.MEMORY,
                f"this dictionary needs about {need >> 20} MB, {free >> 20} MB is available",
            )
        switches.append(f"-md{options.dictionary_bytes // 1024}k")
    switches.append("-s" if options.solid else "-s-")
    if options.volume_bytes is not None:
        switches.append(f"-v{options.volume_bytes}b")
    if options.recovery_percent is not None:
        switches.append(f"-rr{options.recovery_percent}p")
    if options.recovery_volumes is not None:
        if options.volume_bytes is None or options.recovery_volumes < 1:
            raise ArchiveError(ErrorKind.USAGE, "recovery volumes need an archive in volumes")
        switches.append(f"-rv{options.recovery_volumes}")
    if options.test_after:
        switches.append("-t")
    # Never "-p-" here: when adding, rar takes it as the password "-".
    if secret:
        switches.append("-hp" if options.encrypt_names else "-p")
    return switches


def create(
    engine: RarEngine,
    options: CreateOptions,
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    secret = check_password(options.password)
    switches = _switches(options, secret)
    base, names = _sources(options)
    target = Path(os.path.abspath(options.archive))
    command = _COMMANDS[options.update_mode]
    # The engine asks twice when creating, and once more to test.
    stdin = None if secret is None else secret * (4 if options.test_after else 2)

    def call(archive: Path, extra: list[str]) -> tuple[Report, int]:
        argv = [str(engine.path), command, *switches, *extra, "-@", "--", str(archive), *names]
        result, done = run_engine(argv, stdin, base, progress, control)
        if result.cancelled or result.exit_code not in _KEPT:
            raise failure(result, secret)
        outcome = report(result, secret)
        outcome.files_done = done
        return outcome, result.exit_code

    if sum(len(os.fsencode(name)) + 9 for name in names) > os.sysconf("SC_ARG_MAX") // 2:
        raise ArchiveError(ErrorKind.LIMIT, "too many sources; add their folder instead")

    if os.path.lexists(target):
        if options.volume_bytes is not None:
            raise ArchiveError(ErrorKind.CREATE, f"already exists: {target}")
        real = Path(os.path.realpath(target))
        _require_rar(real)
        # The engine works on a temporary copy of an existing archive.
        return call(real, [])[0]

    if options.update_mode is UpdateMode.FRESHEN:
        raise ArchiveError(ErrorKind.NO_FILES, "there is no archive to freshen")
    stem = target.name[:-4] if target.name.lower().endswith(".rar") else target.name
    part = re.compile(re.escape(stem) + r"\.part\d+\.(?:rar|rev)")
    try:
        if options.volume_bytes is not None:
            taken = [name for name in os.listdir(target.parent) if part.fullmatch(name)]
            if taken:
                raise ArchiveError(ErrorKind.CREATE, f"already exists: {taken[0]!r}")
        stage = Path(tempfile.mkdtemp(prefix=".day41-", dir=target.parent))
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target.parent}") from error
    try:
        inside = os.path.relpath(os.path.realpath(stage), os.path.realpath(base))
        exclude = [] if inside.startswith(".." + os.sep) else [f"-x{inside}"]
        outcome, _ = call(stage / "out.rar", exclude)
        made = sorted(os.listdir(stage))
        if not made:
            raise ArchiveError(ErrorKind.NO_FILES, "the engine made no archive")
        finals = [
            target if name == "out.rar" else target.parent / (stem + name.removeprefix("out"))
            for name in made
        ]
        _publish([stage / name for name in made], finals)
        return outcome
    finally:
        remove_tree(stage)


def _require_rar(path: Path) -> None:
    try:
        with path.open("rb") as stream:
            head = stream.read(4)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
    if head not in (b"Rar!", b"\x7fELF") and not head.startswith(b"MZ"):
        raise ArchiveError(ErrorKind.CREATE, f"exists and is not a RAR archive: {path}")
    if "*" in path.name or "?" in path.name:
        raise ArchiveError(ErrorKind.OPEN, "rename the archive: it contains * or ?")


def _publish(made: list[Path], finals: list[Path]) -> None:
    moved: list[tuple[Path, Path]] = []
    try:
        for source, final in zip(made, finals, strict=True):
            rename_new(source, final)
            moved.append((source, final))
    except OSError as error:
        for source, final in moved:
            os.replace(final, source)
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {error.filename}") from error
