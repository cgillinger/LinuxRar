"""Exit codes, passwords and error text shared by the RAR operations."""

from __future__ import annotations

import signal

from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import Report
from day41.process.runner import RunResult

# rar silently truncates longer passwords.
_PASSWORD_LIMIT = 127
DETAIL_LIMIT = 2000
_PROBLEM_LIMIT = 50
_PROMPTS = ("Enter password (will not be echoed):", "Reenter password:")
EXIT_KINDS = {
    1: ErrorKind.WARNING,
    2: ErrorKind.FATAL,
    3: ErrorKind.CHECKSUM,
    4: ErrorKind.LOCKED,
    5: ErrorKind.WRITE,
    6: ErrorKind.OPEN,
    7: ErrorKind.USAGE,
    8: ErrorKind.MEMORY,
    9: ErrorKind.CREATE,
    10: ErrorKind.NO_FILES,
    11: ErrorKind.WRONG_PASSWORD,
    12: ErrorKind.READ,
    13: ErrorKind.BAD_ARCHIVE,
    14: ErrorKind.DELETE,
    15: ErrorKind.LIMIT,
    255: ErrorKind.CANCELLED,
    -signal.SIGXFSZ: ErrorKind.WRITE,
}


def error_kind(exit_code: int, stderr: str, has_password: bool) -> ErrorKind:
    kind = EXIT_KINDS.get(exit_code, ErrorKind.UNKNOWN)
    # A rejected stdin password can end as a read error on stdin after a new prompt.
    if kind is ErrorKind.READ and has_password and "Read error in the file stdin" in stderr:
        kind = ErrorKind.WRONG_PASSWORD
    # A refused password exits 6 when listing with "-v" and 13 when updating.
    if kind in (ErrorKind.OPEN, ErrorKind.BAD_ARCHIVE) and "Incorrect password" in stderr:
        kind = ErrorKind.WRONG_PASSWORD
    # A full disk makes the engine ask "Retry, Abort" and meet the end of stdin.
    if kind is ErrorKind.READ and "Write error in the file" in stderr:
        kind = ErrorKind.WRITE
    if kind is ErrorKind.WRONG_PASSWORD and not has_password:
        kind = ErrorKind.PASSWORD_REQUIRED
    return kind


def check_password(password: str | None) -> bytes | None:
    """The line to send on stdin, or ``None``."""
    if not password:
        return None
    if any(char in password for char in "\n\r\0"):
        raise ArchiveError(ErrorKind.USAGE, "the password contains a newline or NUL")
    if len(password) > _PASSWORD_LIMIT:
        raise ArchiveError(ErrorKind.USAGE, f"the password exceeds {_PASSWORD_LIMIT} characters")
    try:
        return password.encode() + b"\n"
    except UnicodeEncodeError:
        # "from None": the original exception carries the password.
        raise ArchiveError(ErrorKind.USAGE, "the password is not valid text") from None


def clean(stderr: bytes, secret: bytes | None) -> str:
    """Engine messages without prompts and, to be certain, without the password."""
    text = stderr.decode("utf-8", "replace")
    for prompt in _PROMPTS:
        text = text.replace(prompt, "")
    if secret:
        text = text.replace(secret[:-1].decode(), "***")
    return text.strip()


def failure(result: RunResult, secret: bytes | None) -> ArchiveError:
    if result.cancelled:
        return ArchiveError(ErrorKind.CANCELLED)
    detail = clean(result.stderr, secret)
    kind = error_kind(result.exit_code, result.stderr.decode("utf-8", "replace"), bool(secret))
    return ArchiveError(kind, detail[-DETAIL_LIMIT:], result.exit_code)


def report(result: RunResult, secret: bytes | None) -> Report:
    lines = [line.strip() for line in clean(result.stderr, secret).split("\n")]
    worst = None if result.exit_code == 0 else EXIT_KINDS.get(result.exit_code, ErrorKind.UNKNOWN)
    return Report(problems=[line for line in lines if line][:_PROBLEM_LIMIT], worst=worst)
