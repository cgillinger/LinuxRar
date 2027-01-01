"""Repair, reconstruction from recovery volumes and adding a recovery record (ADR 0006).

The engine exits 0 also when a repair lost data or a reconstruction was impossible,
so no verdict here rests on its exit code or text.

Which files survived is decided by extracting the repaired copy into a private folder
without "-kb": the engine then deletes every file that fails its checksum. A file is
intact if it is there, at its listed place, with its listed size. No name is ever
parsed out of the engine's messages.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from itertools import count
from pathlib import Path

from day41.backends.rar.common import clean, failure
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.rar.progress import ProgressParser
from day41.backends.rar.sandbox import run
from day41.backends.shared.files import remove_tree, rename_new
from day41.backends.shared.stage import stored_name
from day41.backends.shared.swap import private_copy
from day41.core import volumes
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    JobControl,
    Progress,
    ProgressCallback,
    ReconstructReport,
    RepairOptions,
    RepairReport,
    RepairResult,
    Report,
    VolumeRepairReport,
)
from day41.process.runner import RunResult

Lister = Callable[[Path], ArchiveListing]

_SWITCHES = ["-cfg-", "-idc", "-c-", "-y"]
_PASSWORD_ERRORS = (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD)
_VOLUME = re.compile(r"(?P<stem>.+)\.part(?P<number>\d+)\.(?:rar|rev)", re.IGNORECASE)
# 3 is damage in what was read, 11 a password that a repair does not need for its record.
_REPAIRED = frozenset({0, 1, 3, 10, 11})
_BLOCK = 1 << 20


def _password(secret: bytes | None) -> str:
    return "-p" if secret else "-p-"


def _check_cancel(control: JobControl) -> None:
    if control.cancel.is_set():
        raise ArchiveError(ErrorKind.CANCELLED)


def _stage(folder: Path) -> Path:
    try:
        return Path(tempfile.mkdtemp(prefix=".day41-", dir=folder))
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {folder}") from error


def _publish_new(source: Path, folder: Path, name: str) -> Path:
    """Move ``source`` to ``name``, or to "name(1).ext" and so on. Never overwrites."""
    stem, suffix = os.path.splitext(name)
    for number in count():
        target = folder / (name if number == 0 else f"{stem}({number}){suffix}")
        try:
            rename_new(source, target)
        except FileExistsError:
            continue
        except OSError as error:
            raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {target}") from error
        return target
    raise AssertionError  # count() does not end


def _verdicts(
    engine: RarEngine,
    repaired: Path,
    folder: Path,
    entries: list[ArchiveEntry],
    secret: bytes | None,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> tuple[list[str], list[str], bool]:
    """Intact names, damaged names and whether the engine found nothing wrong."""
    argv = [str(engine.path), "x", *_SWITCHES, "-o+", f"-limd{max(free(folder), 1)}b"]
    argv += [_password(secret), "--", str(repaired)]
    result, _ = run_engine(argv, secret, folder, progress, control)
    if result.cancelled or result.exit_code not in (0, 1, 3, 9, 10):
        raise failure(result, secret)
    places = Counter(stored_name(entry.path) for entry in entries if not entry.is_dir)
    intact: list[str] = []
    damaged: list[str] = []
    for entry in entries:
        if entry.is_dir:
            continue
        good = entry.link_target is not None
        if not good:
            place = stored_name(entry.path)
            try:
                info = os.lstat(folder / place)
                good = (
                    stat.S_ISREG(info.st_mode)
                    and info.st_size == entry.size
                    # Two entries for one place cannot be told apart unless all is well.
                    and (places[place] == 1 or result.exit_code == 0)
                )
            except (OSError, ValueError):
                good = False
        (intact if good else damaged).append(entry.path)
    return intact, damaged, result.exit_code == 0


def repair(
    engine: RarEngine,
    archive: Path,
    options: RepairOptions,
    secret: bytes | None,
    lister: Lister,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> RepairReport | VolumeRepairReport:
    before: ArchiveListing | None = None
    try:
        before = lister(archive)
    except ArchiveError as error:
        if error.kind in (*_PASSWORD_ERRORS, ErrorKind.CANCELLED, ErrorKind.ENGINE_MISSING):
            raise
    if before is not None:
        if secret is None and any(entry.encrypted for entry in before.entries):
            raise ArchiveError(ErrorKind.PASSWORD_REQUIRED, "needed to check the result")

    destination = Path(os.path.abspath(options.destination))
    try:
        destination.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ArchiveError(ErrorKind.CREATE, f"{error.strerror}: {destination}") from error
    if before.volume if before is not None else volumes.is_volume(archive) is True:
        return _repair_set(engine, archive, destination, secret, free, progress, control)
    stage = _stage(destination)
    try:
        built, checked = stage / "built", stage / "checked"
        built.mkdir()
        checked.mkdir()
        argv = [str(engine.path), "r", *_SWITCHES, _password(secret), "--", str(archive)]
        output: list[bytes] = []

        result = _run_keeping(argv, secret, built, progress, control, output)
        if result.cancelled or result.exit_code not in _REPAIRED:
            raise failure(result, secret)
        # Only what comes before the first name the engine found again.
        text = b"".join(output).split(b"\nFound  ")[0]
        outcome = RepairReport()
        outcome.had_recovery_record = b"Data recovery record found" in text
        blocks = re.search(rb"\n(\d+) blocks are recovered", text)
        outcome.blocks_recovered = int(blocks[1]) if blocks else 0
        made = sorted(os.listdir(built))  # "fixed." sorts before "rebuilt."
        # With a record and nothing to correct the engine leaves no file at all. The
        # copy it would have written is the archive as it is, and is judged like any.
        if not made and outcome.had_recovery_record and before is not None:
            made = ["fixed.copy"]
            shutil.copyfile(archive, built / made[0])
        after: ArchiveListing | None = None
        if made:
            try:
                after = lister(built / made[0])
            except ArchiveError as error:
                if error.kind is not ErrorKind.BAD_ARCHIVE:
                    raise
        clean_exit = False
        if after is not None:
            outcome.intact, outcome.damaged, clean_exit = _verdicts(
                engine, built / made[0], checked, after.entries, secret, free, progress, control
            )
        if before is not None:
            listed = Counter(e.path for e in before.entries if not e.is_dir)
            found = Counter(e.path for e in after.entries if not e.is_dir) if after else Counter()
            outcome.lost = list((listed - found).elements())
        _check_cancel(control)
        outcome.files_done = len(outcome.intact)
        outcome.problems = [line for line in clean(result.stderr, secret).split("\n") if line][:50]
        usable = after is not None and bool(
            outcome.intact or (after.entries and not outcome.damaged)
        )
        if not usable:
            outcome.worst = ErrorKind.BAD_ARCHIVE
            return outcome
        # A rebuilt copy of an archive that could not be listed whole may miss
        # files that nothing can name.
        unknown = made[0].startswith("rebuilt.") and (before is None or bool(before.warnings))
        if clean_exit and not (outcome.damaged or outcome.lost or unknown):
            outcome.result = RepairResult.COMPLETE
        else:
            outcome.result = RepairResult.PARTIAL
            outcome.worst = ErrorKind.CHECKSUM
        prefix = made[0].split(".", 1)[0]
        outcome.output = _publish_new(built / made[0], destination, f"{prefix}.{archive.name}")
        return outcome
    finally:
        remove_tree(stage)


def _repair_set(
    engine: RarEngine,
    archive: Path,
    destination: Path,
    secret: bytes | None,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> VolumeRepairReport:
    """Repair every volume with its own recovery record. The verdict is a test of the
    whole set with the repaired copies in place of the damaged volumes."""
    folder = archive.parent
    try:
        names = [n for n in _members(archive) if not n.lower().endswith(".rev")]
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {folder}") from error
    if not names:
        raise ArchiveError(ErrorKind.NO_FILES, "no volumes of this set are regular files")
    names.sort(key=_number)
    steps = len(names) + 1  # the last one tests the set

    def share(step: int) -> ProgressCallback:
        def update(value: Progress) -> None:
            if value.total_percent is not None:
                total = (step * 100 + value.total_percent) // steps
                value = replace(value, total_percent=total)
            progress(value)

        return update

    stage = _stage(destination)
    try:
        outcome = VolumeRepairReport(total=len(names))
        fixed: dict[str, Path] = {}
        for step, name in enumerate(names):
            _check_cancel(control)
            built = stage / f"built{step}"
            built.mkdir()
            had_record = _repair_one(
                engine, folder / name, built, secret, share(step), control, outcome
            )
            if not had_record:
                outcome.unprotected.append(name)
                continue
            made = os.listdir(built)
            copy = next((built / m for m in made if m.startswith("fixed.")), None)
            if not made:
                continue  # the record found nothing to correct
            if copy is not None:
                # Only a copy that the record now finds whole counts as repaired.
                again = stage / f"again{step}"
                again.mkdir()
                whole = _repair_one(engine, copy, again, secret, share(step), control, outcome)
                if whole and not os.listdir(again):
                    fixed[name] = copy
                    continue
            outcome.failed.append(name)

        whole_set = stage / "set"
        whole_set.mkdir()
        untouched = [name for name in names if name not in fixed]
        _mirror(folder, whole_set, untouched, free, control)
        for name, copy in fixed.items():
            try:
                os.link(copy, whole_set / name)
            except OSError:
                shutil.copyfile(copy, whole_set / name)
        if _number(names[0]) == 1:
            argv = [str(engine.path), "t", *_SWITCHES, _password(secret), "--"]
            argv.append(str(whole_set / names[0]))
            tested, _ = run_engine(argv, secret, whole_set, share(len(names)), control)
            refused = failure(tested, secret)
            if tested.cancelled or (tested.exit_code and refused.kind in _PASSWORD_ERRORS):
                raise refused
            outcome.complete = tested.exit_code == 0
            missing = tested.exit_code == 6
        else:
            missing = True
        if missing:
            outcome.missing = volumes.missing_for(folder / names[0], reported=True)
        if outcome.complete:  # whatever a record or the lack of one said
            outcome.failed, outcome.unprotected = [], []
        _check_cancel(control)
        for name, copy in fixed.items():
            outcome.repaired.append(name)
            outcome.outputs.append(_publish_new(copy, destination, f"fixed.{name}"))
        outcome.files_done = len(fixed)
        if outcome.failed or not outcome.complete:
            outcome.worst = ErrorKind.CHECKSUM
        return outcome
    except OSError as error:
        raise ArchiveError(ErrorKind.WRITE, f"{error.strerror}: {error.filename}") from error
    finally:
        remove_tree(stage)


def _repair_one(
    engine: RarEngine,
    volume: Path,
    built: Path,
    secret: bytes | None,
    progress: ProgressCallback,
    control: JobControl,
    outcome: VolumeRepairReport,
) -> bool:
    """Run "rar r" on one volume into ``built``. Whether it had a recovery record."""
    argv = [str(engine.path), "r", *_SWITCHES, _password(secret), "--", str(volume)]
    output: list[bytes] = []
    result = _run_keeping(argv, secret, built, progress, control, output)
    refused = failure(result, secret)
    if result.cancelled or (result.exit_code and refused.kind in _PASSWORD_ERRORS):
        raise refused
    if result.exit_code not in _REPAIRED:
        outcome.problems += [line for line in refused.detail.split("\n") if line][:5]
        return False
    return b"Data recovery record found" in b"".join(output).split(b"\nFound  ")[0]


def _run_keeping(
    argv: list[str],
    stdin: bytes | None,
    cwd: Path,
    progress: ProgressCallback,
    control: JobControl,
    output: list[bytes],
) -> RunResult:
    """Like ``run_engine``, but the text is kept too."""
    parser = ProgressParser()

    def on_stdout(data: bytes) -> None:
        if sum(map(len, output)) < _BLOCK:
            output.append(data)
        for update in parser.feed(data.decode("utf-8", "replace")):
            progress(update)

    try:
        return run(argv, stdin=stdin, cwd=cwd, control=control, on_stdout=on_stdout)
    except OSError as error:
        raise ArchiveError(ErrorKind.ENGINE_MISSING, str(error.strerror)) from error


def _members(volume: Path) -> list[str]:
    """The regular files of exactly the set that ``volume`` belongs to, with its
    recovery volumes."""
    given = _VOLUME.fullmatch(volume.name)
    old = None if given else volumes.parse(volume.name)
    if given is None and old is None:
        raise ArchiveError(ErrorKind.USAGE, "not named like a volume")
    stem = given["stem"] if given else old.stem if old else ""
    if set(stem) & set("*?"):
        raise ArchiveError(ErrorKind.OPEN, "rename the set: it contains * or ?")
    # RAR 7.30 makes no old-style sets, so the names of their recovery volumes are
    # not verified: any of these beside the volumes is handed to the engine.
    old_rev = re.compile(re.escape(stem) + r"(?:_\d+_\d+_\d+|\.r\d\d)?\.(?i:rev)")

    def belongs(name: str) -> bool:
        if given:
            match = _VOLUME.fullmatch(name)
            return bool(
                match and match["stem"] == stem and len(match["number"]) == len(given["number"])
            )
        other = volumes.parse(name)
        if other is not None and other.old and other.stem == stem:
            return True
        return old_rev.fullmatch(name) is not None

    with os.scandir(volume.parent) as items:
        return sorted(
            item.name
            for item in items
            if belongs(item.name) and item.is_file(follow_symlinks=False)
        )


def _mirror(
    folder: Path, work: Path, names: list[str], free: Callable[[Path], int], control: JobControl
) -> None:
    """Hard links, or copies where the file system has none and there is room."""
    for index, name in enumerate(names):
        _check_cancel(control)
        try:
            os.link(folder / name, work / name, follow_symlinks=False)
        except OSError as error:
            needed = sum((folder / left).stat().st_size for left in names[index:])
            # The engine also writes the restored volumes.
            if free(work) < needed * 2:
                raise ArchiveError(ErrorKind.WRITE, "not enough space to work on a copy") from error
            shutil.copyfile(folder / name, work / name)


def reconstruct(
    engine: RarEngine,
    volume: Path,
    secret: bytes | None,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> ReconstructReport:
    folder = Path(os.path.abspath(volume)).parent
    try:
        names = _members(folder / volume.name)
    except OSError as error:
        raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {folder}") from error
    revs = [name for name in names if name.lower().endswith(".rev")]
    if not revs:
        raise ArchiveError(ErrorKind.NO_FILES, "there are no recovery volumes for this set")
    work = _stage(folder)
    try:
        _mirror(folder, work, names, free, control)
        inodes = {name: os.lstat(work / name).st_ino for name in names}
        start = next((name for name in names if name not in revs), revs[0])
        argv = [str(engine.path), "rc", *_SWITCHES, "-p-", "--", str(work / start)]
        result, _ = run_engine(argv, None, work, progress, control)
        if result.cancelled or result.exit_code not in (0, 1, 3):
            raise failure(result, secret)

        volumes = [n for n in _members(work / start) if not n.lower().endswith(".rev")]
        restored = [n for n in volumes if os.lstat(work / n).st_ino != inodes.get(n)]
        if not volumes:
            raise ArchiveError(ErrorKind.NO_FILES, "too few recovery volumes")
        first = min(volumes, key=_number)
        # "rar t" also checks recovery volumes, and a damaged one says nothing about
        # the data. These are only links or copies.
        for name in revs:
            os.unlink(work / name)
        argv = [str(engine.path), "t", *_SWITCHES, _password(secret), "--", str(work / first)]
        tested, done = run_engine(argv, secret, work, progress, control)
        if tested.cancelled or tested.exit_code != 0 or _number(first) != 1:
            refused = failure(tested, secret)
            if tested.cancelled or refused.kind in _PASSWORD_ERRORS:
                raise refused
            why = "the set cannot be restored; too few recovery volumes or too much damage"
            raise ArchiveError(ErrorKind.CHECKSUM, f"{why}\n{refused.detail}".strip())
        _check_cancel(control)
        outcome = ReconstructReport()
        outcome.files_done = done
        outcome.complete = True
        outcome.restored = [folder / name for name in restored]
        outcome.set_aside = _swap(folder, work, restored, set(names))
        return outcome
    except OSError as error:
        raise ArchiveError(ErrorKind.WRITE, f"{error.strerror}: {error.filename}") from error
    finally:
        remove_tree(work)


def _number(name: str) -> int:
    match = _VOLUME.fullmatch(name)
    if match:
        return int(match["number"])
    volume = volumes.parse(name)
    return volume.number if volume else 0


def _swap(folder: Path, work: Path, restored: list[str], members: set[str]) -> list[Path]:
    """Set damaged originals aside and move the restored volumes in, or change nothing."""
    moves: list[tuple[Path, Path]] = []  # (from, to), for rollback

    def move(source: Path, target: Path) -> None:
        rename_new(source, target)
        moves.append((source, target))

    set_aside = []
    done = False
    try:
        for name in restored:
            target = folder / name
            if name in members:
                for number in count():
                    bad = folder / (f"{name}.bad" if number == 0 else f"{name}.bad({number})")
                    if not os.path.lexists(bad):
                        break
                move(target, bad)
                set_aside.append(bad)
            move(work / name, target)
        done = True
        return set_aside
    finally:
        if not done:
            for source, target in reversed(moves):
                os.replace(target, source)


def protect(
    engine: RarEngine,
    archive: Path,
    percent: int,
    secret: bytes | None,
    lister: Lister,
    free: Callable[[Path], int],
    progress: ProgressCallback,
    control: JobControl,
) -> Report:
    if not 1 <= percent <= 1000:  # the limit in RARLAB's manual
        raise ArchiveError(ErrorKind.USAGE, "the recovery record must be 1 to 1000 percent")
    listing = lister(archive)
    if listing.volume:
        raise ArchiveError(ErrorKind.USAGE, "volumes get a recovery record when they are created")
    if listing.locked:
        raise ArchiveError(ErrorKind.LOCKED, "the archive is locked")
    if listing.damaged:
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the archive is damaged; repair it first")
    with private_copy(archive, control, free, progress, 100 + percent) as work:
        argv = [str(engine.path), f"rr{percent}p", *_SWITCHES, _password(secret)]
        result, _ = run_engine([*argv, "--", str(work.path)], secret, work.stage, progress, control)
        if result.cancelled or result.exit_code != 0:
            raise failure(result, secret)
        if not lister(work.path).recovery_record:
            raise ArchiveError(ErrorKind.BAD_ARCHIVE, "the engine added no recovery record")
        work.commit(control)
        return Report(files_done=1)
