"""Reading and writing the extra file and the comment inside an archive."""

from __future__ import annotations

from pathlib import Path

from day41.backends.rar.common import failure
from day41.backends.rar.engine import RarEngine
from day41.backends.rar.job import run_engine
from day41.backends.shared import linux
from day41.core.metadata import MEMBER_NAME
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import JobControl, Progress

COMMENT_LIMIT = 64 * 1024
_SWITCHES = ["-cfg-", "-idc", "-c-", "-y"]


def _ignore(progress: Progress) -> None:
    pass


def encode_comment(comment: str) -> bytes:
    try:
        data = comment.encode()
    except UnicodeEncodeError:
        raise ArchiveError(ErrorKind.USAGE, "the comment is not valid text") from None
    if len(data) > COMMENT_LIMIT or "\0" in comment:
        raise ArchiveError(ErrorKind.USAGE, f"the comment exceeds {COMMENT_LIMIT} bytes or has NUL")
    return data


def read_extra(
    engine: RarEngine,
    archive: Path,
    stage: Path,
    secret: bytes | None,
    control: JobControl,
) -> dict[str, linux.Record] | None:
    """``None`` if it is faulty."""
    folder = stage / "old"
    folder.mkdir()
    argv = [str(engine.path), "x", *_SWITCHES, f"-limd{linux.LIMIT}b"]
    argv += [*(["-p"] if secret else []), "--", str(archive), MEMBER_NAME]
    result, _ = run_engine(argv, secret, folder, _ignore, control)
    if result.cancelled or result.exit_code not in (0, 10, 15):
        raise failure(result, secret)
    return linux.read(folder / MEMBER_NAME) if result.exit_code == 0 else None


def write_extra(
    engine: RarEngine,
    archive: Path,
    stage: Path,
    items: dict[str, linux.Record],
    secret: bytes | None,
    control: JobControl,
) -> None:
    """Replace the extra file, or remove it when nothing is left to say."""
    folder = stage / "new"
    folder.mkdir()
    password = ["-p"] if secret else []
    if items:
        (folder / MEMBER_NAME).write_bytes(linux.encode(items))
        argv = [str(engine.path), "a", *_SWITCHES, *password]
        stdin = None if secret is None else secret * 2
    else:
        argv = [str(engine.path), "d", *_SWITCHES, *password]
        stdin = secret
    argv.append(f"-w{stage}")  # the only folder where it may put its temporary file
    result, _ = run_engine(
        [*argv, "--", str(archive), MEMBER_NAME], stdin, folder, _ignore, control
    )
    # 10: there was no extra file to remove.
    if result.cancelled or result.exit_code not in (0, 10):
        raise failure(result, secret)
