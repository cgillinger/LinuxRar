"""Create and update archives."""

from __future__ import annotations

import os
import re
import tempfile
import time
from collections.abc import Callable
from fnmatch import fnmatchcase
from pathlib import Path

from day41.backends.rar.common import check_password, failure, report
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.rar.member import encode_comment, read_extra, write_extra
from day41.backends.shared import linux
from day41.backends.shared.after import Snapshot, remove_sources, snapshot
from day41.backends.shared.files import remove_tree, rename_new
from day41.backends.shared.sources import Sources, find_sources, shown, stored_as
from day41.backends.shared.swap import private_copy
from day41.core.metadata import MEMBER_NAME
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import (
    AfterArchiving,
    CreateOptions,
    JobControl,
    PathMode,
    ProgressCallback,
    Report,
    UpdateMode,
)

_COMMANDS = {UpdateMode.ADD_REPLACE: "a", UpdateMode.ADD_UPDATE: "u", UpdateMode.FRESHEN: "f"}
_GIB = 1024**3
# The engine finished and the archive is usable; trouble is with single files.
_KEPT = frozenset({0, 1, 6})
# "[<ndays>d][<nhours>h][<nminutes>m][<nseconds>s]", the manual's -tn and -to period.
_PERIOD = re.compile(r"(?=\d)(\d+d)?(\d+h)?(\d+m)?(\d+s)?", re.ASCII)
_TIME_FILTERS = ("-ta", "-tb", "-tn", "-to")
# 1980-01-01: never the newest file of an archive.
_OLD = 315_532_800
Lister = Callable[[Path], ArchiveListing]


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
                    ErrorKind.WILDCARD,
                    f"{part!r} would also match other names; add its folder or rename it",
                )
        folder = os.path.join(folder, part)


def _date(stamp_ns: int) -> str:
    return time.strftime("%Y%m%d%H%M%S", time.localtime(stamp_ns // 1_000_000_000))


def _masks(masks: list[str]) -> list[str]:
    for mask in masks:
        # "-x@name" would read a list of masks from a file.
        if not mask or mask.startswith("@") or ";" in mask or "\0" in mask:
            raise ArchiveError(ErrorKind.USAGE, f"not a usable mask: {mask!r}")
    return masks


def _period(text: str) -> str:
    if not _PERIOD.fullmatch(text):
        raise ArchiveError(ErrorKind.USAGE, f"not a time period: {text!r}")
    return text


def _time_switches(options: CreateOptions) -> list[str]:
    # -ts[m,c,a,p][+,-,1]: "1" is 1 second precision, "-" does not save that time.
    precision = "1" if options.whole_seconds else ""
    switches = []
    if not options.store_mtime:
        switches.append("-tsm-")
    elif precision:
        switches.append("-tsm1")
    if options.store_ctime:
        switches.append(f"-tsc{precision}")
    if options.store_atime:
        switches.append(f"-tsa{precision}")
    if options.preserve_atime:
        switches.append("-tsp")
    # -ta<date>, -tb<date>: YYYYMMDDHHMMSS, local time.
    if options.newer_than_ns is not None:
        switches.append(f"-ta{_date(options.newer_than_ns)}")
    if options.older_than_ns is not None:
        switches.append(f"-tb{_date(options.older_than_ns)}")
    # -tn<time>, -to<time>: a period such as 15d or 2h30m before now.
    if options.newer_than is not None:
        switches.append(f"-tn{_period(options.newer_than)}")
    if options.older_than is not None:
        switches.append(f"-to{_period(options.older_than)}")
    if options.keep_archive_time and options.newest_archive_time:
        raise ArchiveError(ErrorKind.USAGE, "one archive time at a time")
    if options.keep_archive_time:
        switches.append("-tk")
    if options.newest_archive_time:
        switches.append("-tl")
    return switches


def _extra_switches(options: CreateOptions) -> list[str]:
    switches = [f"-x{mask}" for mask in _masks(options.exclude)]
    if options.store_only:
        switches.append("-ms" + ";".join(_masks(options.store_only)))
    if options.into:
        if "\0" in options.into or ".." in options.into.split("/"):
            raise ArchiveError(ErrorKind.USAGE, "not a folder inside an archive")
        switches.append(f"-ap{options.into.strip('/')}")
    if options.path_mode is PathMode.FULL:
        switches.append("-ep2")
    elif options.path_mode is PathMode.NONE:
        switches.append("-ep")
    if options.update_mode is UpdateMode.SKIP_EXISTING:
        switches.append("-o-")
    if options.update_mode is UpdateMode.SYNCHRONIZE:
        switches += ["-u", "-as"]
    switches += _time_switches(options)
    if options.keep_versions is not None:
        switches.append(f"-ver{options.keep_versions or ''}")
    if options.quick_open is not None:
        switches.append("-qo+" if options.quick_open else "-qo-")
    if options.blake2:
        switches.append("-htb")
    if options.identical_as_references:
        switches.append("-oi")
    if options.hard_links:
        switches.append("-oh")
    if options.store_owner:
        switches.append("-ow")
    if options.threads is not None:
        if not 1 <= options.threads <= 64:
            raise ArchiveError(ErrorKind.USAGE, "threads must be 1 to 64")
        switches.append(f"-mt{options.threads}")
    if options.long_range is not None and options.level:
        switches.append("-mcl+" if options.long_range else "-mcl-")
    return switches


def _switches(options: CreateOptions, secret: bytes | None) -> list[str]:
    if not 0 <= options.level <= 5:
        raise ArchiveError(ErrorKind.USAGE, "the compression level must be 0 to 5")
    switches = ["-cfg-", "-idc", "-c-", f"-m{options.level}", *_extra_switches(options)]
    if not options.follow_symlinks:
        switches.append("-ol")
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
    lister: Lister,
    free: Callable[[Path], int],
) -> Report:
    secret = check_password(options.password)
    switches = _switches(options, secret)
    sources = find_sources(options)
    base, names = sources.base, sources.names
    for name in names:
        _check_wildcard(base, name)
    target = Path(os.path.abspath(options.archive))
    command = _COMMANDS.get(options.update_mode, "a")
    # One line for the password, one to confirm it and one to test. rar 7.30 reads
    # only the first from a pipe; a spare line does no harm, a missing one might.
    stdin = None if secret is None else secret * (3 if options.test_after else 2)
    existing = os.path.lexists(target)
    if existing and options.update_mode is UpdateMode.ASK:
        raise ArchiveError(ErrorKind.USAGE, "what to replace has not been decided")
    items = sources.items
    if options.members is not None:
        if not existing or not set(options.members) <= set(items):
            raise ArchiveError(ErrorKind.USAGE, "not files among the sources")
        items = options.members
        names = [os.path.relpath(item, base) for item in items]
        for name in names:
            _check_wildcard(base, name)
    sync = existing and options.update_mode is UpdateMode.SYNCHRONIZE
    if options.keep_linux_metadata:
        if any(os.path.basename(item) == MEMBER_NAME for item in sources.items):
            raise ArchiveError(ErrorKind.USAGE, f"{MEMBER_NAME} is taken; rename that file")
    records = {}
    if options.keep_linux_metadata:
        for item in items:
            if record := linux.collect(item):
                records[stored_as(item, base, options.path_mode, options.into)] = record

    # Before the engine reads anything, so that later changes show.
    before: Snapshot = {}
    if options.after is not AfterArchiving.KEEP:
        try:
            before = snapshot(sources.items)
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {error.filename}") from error
    with tempfile.TemporaryDirectory(prefix="day41-meta-") as holder:
        extra = Path(holder) / MEMBER_NAME
        comment: list[str] = []
        if options.comment is not None:
            (Path(holder) / "comment").write_bytes(encode_comment(options.comment))
            comment = [f"-z{Path(holder) / 'comment'}"]
        if records:
            extra.write_bytes(linux.encode(records))
            if options.newest_archive_time:
                os.utime(extra, (_OLD, _OLD))

        def call(archive: Path, more: list[str], cwd: str, members: list[str]) -> Report:
            # The engine's temporary file would else end up among the sources.
            used = switches
            if cwd == holder:  # the filters are about the user's files, not our extra one
                used = [s for s in switches if not s.startswith(_TIME_FILTERS)]
            argv = [str(engine.path), command, *used, *comment, *more, f"-w{archive.parent}"]
            argv += ["-@", "--", str(archive), *members]
            result, done = run_engine(argv, stdin, cwd, progress, control)
            # 10: nothing needed doing, which these two modes are content with.
            content = existing and (
                options.members is not None
                or options.update_mode in (UpdateMode.SYNCHRONIZE, UpdateMode.SKIP_EXISTING)
            )
            kept = _KEPT | {10} if content else _KEPT
            if result.cancelled or result.exit_code not in kept:
                error = failure(result, secret)
                # Exit 10 has one likely cause only without masks or a selective mode.
                if (
                    error.kind is ErrorKind.NO_FILES
                    and any(s.startswith(_TIME_FILTERS) for s in used)
                    and not options.exclude
                    and (not existing or options.update_mode is UpdateMode.ADD_REPLACE)
                ):
                    raise ArchiveError(ErrorKind.FILTERED_OUT, error.detail, error.exit_code)
                raise error
            outcome = report(result, secret)
            if result.exit_code == 10:
                outcome.worst, outcome.problems = None, []
            outcome.files_done = done
            return outcome

        if sum(len(os.fsencode(name)) + 9 for name in names) > os.sysconf("SC_ARG_MAX") // 2:
            raise ArchiveError(ErrorKind.LIMIT, "too many sources; add their folder instead")

        if existing:
            if options.volume_bytes is not None:
                raise ArchiveError(ErrorKind.CREATE, f"already exists: {target}")
            real = Path(os.path.realpath(target))
            _require_rar(real)
            listing = lister(real)
            has_extra = any(entry.path == MEMBER_NAME for entry in listing.entries)
            if not (has_extra or records or sync):
                # The engine works on a temporary copy of an existing archive.
                outcome = call(real, [], base, names)
            else:
                walked = {stored_as(item, base, options.path_mode, options.into) for item in items}
                with private_copy(real, control, free, progress, 200) as work:
                    old = (
                        read_extra(engine, work.path, work.stage, secret, control)
                        if has_extra
                        else {}
                    )
                    if options.keep_archive_time:  # "-tk" keeps what the copy has
                        was = real.stat()
                        os.utime(work.path, ns=(was.st_atime_ns, was.st_mtime_ns))
                    outcome = call(work.path, [], base, names)
                    if not work.path.exists():
                        raise ArchiveError(ErrorKind.NO_FILES, "this would empty the archive")
                    if has_extra or records:
                        set_by_engine = work.path.stat().st_mtime_ns
                        entries = lister(work.path).entries
                        final = {entry.path for entry in entries}
                        merged = {
                            name: record
                            for name, record in (old or {}).items()
                            if name in final and name not in walked
                        }
                        merged.update({n: r for n, r in records.items() if n in final})
                        if old is None:
                            outcome.problems.append("the old Linux properties were unreadable")
                        write_extra(engine, work.path, work.stage, merged, secret, control)
                        # Writing the extra file must not undo "-tk" or "-tl".
                        if options.keep_archive_time:
                            os.utime(work.path, ns=(set_by_engine, set_by_engine))
                        elif options.newest_archive_time:
                            times = [
                                e.mtime_ns
                                for e in entries
                                if e.path != MEMBER_NAME and e.mtime_ns is not None
                            ]
                            if times:
                                os.utime(work.path, ns=(max(times), max(times)))
                    work.commit(control)
        else:
            outcome = _create_new(
                options, target, sources, extra if records else None, holder, call
            )

    if options.after is not AfterArchiving.KEEP:
        try:
            _remove(engine, options, target, sources, before, outcome, existing, lister, control)
        except OSError as error:
            raise ArchiveError(ErrorKind.DELETE, f"{error.strerror}: {error.filename}") from error
    if sources.special:
        outcome.problems += [
            f"not archived, a pipe, socket or device: {shown(path)}" for path in sources.special
        ]
        outcome.worst = outcome.worst or ErrorKind.WARNING
    return outcome


def _remove(
    engine: RarEngine,
    options: CreateOptions,
    target: Path,
    sources: Sources,
    before: Snapshot,
    outcome: Report,
    existing: bool,
    lister: Lister,
    control: JobControl,
) -> None:
    """Delete or wipe the sources, only after a job without any problem."""
    if sources.special or not outcome.ok or outcome.problems:
        outcome.problems.append("the sources were kept: the job had problems")
        outcome.worst = outcome.worst or ErrorKind.WARNING
        return
    if not (options.store_mtime or not existing):
        outcome.problems.append("the sources were kept: without times nothing can be compared")
        outcome.worst = ErrorKind.WARNING
        return
    first = target
    if options.volume_bytes is not None and not target.exists():
        stem = target.name[:-4] if target.name.lower().endswith(".rar") else target.name
        found = [p for p in target.parent.iterdir() if _first_part(p.name, stem)]
        first = found[0]
    secret = check_password(options.password)
    argv = [str(engine.path), "t", "-cfg-", "-idc", "-c-", "-p" if secret else "-p-"]
    result, _ = run_engine([*argv, "--", str(first)], secret, None, lambda _: None, control)
    if result.cancelled or result.exit_code != 0:
        raise failure(result, secret)
    listing = lister(first)
    stored = {
        item: stored_as(item, sources.base, options.path_mode, options.into) for item in before
    }
    kept = remove_sources(
        before,
        stored,
        listing.entries,
        options.after is AfterArchiving.WIPE,
        options.store_mtime,
        1_000_000_000 if options.whole_seconds else 1,
    )
    if kept:
        outcome.problems += kept[:50]
        outcome.worst = ErrorKind.WARNING


def _first_part(name: str, stem: str) -> bool:
    return re.fullmatch(re.escape(stem) + r"\.part0*1\.rar", name) is not None


def _create_new(
    options: CreateOptions,
    target: Path,
    sources: Sources,
    extra: Path | None,
    holder: str,
    call: Callable[[Path, list[str], str, list[str]], Report],
) -> Report:
    if options.update_mode is UpdateMode.FRESHEN:
        raise ArchiveError(ErrorKind.NO_FILES, "there is no archive to freshen")
    base, names = sources.base, sources.names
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
        unkept = False
        members = names
        # Volumes cannot be added to afterwards. In one run, "-ep1" puts the extra
        # file in the root, but only leaves the others alone if they have no folders.
        if extra is not None and options.volume_bytes is not None:
            # In that one run a filter on older files would leave out the extra one,
            # and so would a filter on newer files once "-tl" has backdated it.
            dropped = options.older_than is not None or options.older_than_ns is not None
            if options.newest_archive_time:
                dropped |= options.newer_than is not None or options.newer_than_ns is not None
            flat = not any(os.sep in n for n in names)
            if options.path_mode is PathMode.RELATIVE and flat and not dropped:
                exclude.append("-ep1")
                members = [*names, str(extra)]
            else:
                unkept = True
        outcome = call(stage / "out.rar", exclude, base, members)
        if extra is not None and options.volume_bytes is None:
            done = outcome.files_done
            call(stage / "out.rar", [], holder, [MEMBER_NAME])
            outcome.files_done = done
        if unkept:
            outcome.problems.append(
                "Linux properties were not kept: volumes of files from different folders "
                "or with a time filter that leaves them out"
            )
            outcome.worst = outcome.worst or ErrorKind.WARNING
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
        raise ArchiveError(ErrorKind.WILDCARD, "rename the archive: it contains * or ?")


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
