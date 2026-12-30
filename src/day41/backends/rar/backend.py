"""Read-only RAR backend (stage 1: listing)."""

from __future__ import annotations

import codecs
import dataclasses
import glob
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from day41.backends.base import Capability
from day41.backends.rar.engine import RarEngine, locate
from day41.backends.rar.libarchive_names import NamedEntry, read_names
from day41.backends.rar.listing import ESCAPE, ListingParser, ParsedListing
from day41.core.models import ArchiveEntry, ArchiveError, ArchiveListing, ErrorKind
from day41.process.runner import RunResult, run

_SIGNATURES = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")
_SFX_PREFIXES = (b"\x7fELF", b"MZ", b"#!")
_SFX_LIMIT = 4 * 1024 * 1024
# rar silently truncates longer passwords.
_PASSWORD_LIMIT = 127
_DETAIL_LIMIT = 2000
# Damage the engine can list around: show what is readable, with a warning.
_READABLE_DAMAGE = frozenset({1, 3})
_EXIT_KINDS = {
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
}


def error_kind(exit_code: int, stderr: str, has_password: bool) -> ErrorKind:
    kind = _EXIT_KINDS.get(exit_code, ErrorKind.UNKNOWN)
    # A rejected stdin password can end as a read error on stdin after a new prompt.
    if kind is ErrorKind.READ and has_password and "Read error in the file stdin" in stderr:
        kind = ErrorKind.WRONG_PASSWORD
    if kind is ErrorKind.WRONG_PASSWORD and not has_password:
        kind = ErrorKind.PASSWORD_REQUIRED
    return kind


def _check_password(password: str | None) -> bytes | None:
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


def _explains(rar: ArchiveEntry, other: NamedEntry) -> bool:
    """True if ``other`` can safely be taken as the same entry as ``rar``."""
    if rar.is_dir != other.is_dir:
        return False
    if not rar.is_dir and rar.link_target is None and other.link_target is None:
        if other.size is not None and other.size != rar.size:
            return False
    # A differing name must have a reason: characters rar cannot print as they are.
    return rar.path == other.path or not other.path.isprintable()


def reconcile(entries: list[ArchiveEntry], names: list[NamedEntry]) -> list[ArchiveEntry] | None:
    """Entries with libarchive's names and targets, or ``None`` if they do not line up."""
    if len(entries) != len(names) or not all(map(_explains, entries, names)):
        return None
    return [
        dataclasses.replace(
            entry, path=other.path, link_target=other.link_target or entry.link_target
        )
        for entry, other in zip(entries, names, strict=True)
    ]


class RarBackend:
    def __init__(self, engine: RarEngine | None = None) -> None:
        self._engine = engine

    @property
    def engine(self) -> RarEngine:
        """Located on first use. Raises ``ArchiveError`` if there is none."""
        if self._engine is None:
            self._engine = locate()
        return self._engine

    @property
    def capabilities(self) -> Capability:
        return Capability.LIST

    def can_open(self, archive: Path) -> bool:
        try:
            if not archive.is_file():
                return False
            with archive.open("rb") as stream:
                head = stream.read(8)
                if head.startswith(_SIGNATURES):
                    return True
                # Self-extracting archives: an executable stub before the signature.
                if not head.startswith(_SFX_PREFIXES):
                    return False
                data = head + stream.read(_SFX_LIMIT)
        except OSError:
            return False
        return any(signature in data for signature in _SIGNATURES)

    def list_archive(
        self,
        archive: Path,
        password: str | None = None,
        *,
        cancel: threading.Event | None = None,
    ) -> ArchiveListing:
        """Blocking. A volume set is listed one volume at a time."""
        secret = _check_password(password)
        path = archive.absolute()
        try:
            with path.open("rb"):
                pass
        except OSError as error:
            raise ArchiveError(ErrorKind.OPEN, f"{error.strerror}: {path}") from error
        self._reject_wildcard(path)

        parser = ListingParser()
        decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
        engine = self.engine  # locate once, before two threads need it
        with ThreadPoolExecutor(max_workers=1) as pool:
            # Both passes read the whole archive, so they run side by side. If the
            # first fails, the second meets the same problem and ends as well.
            names = pool.submit(
                self._run, engine, "lb", path, secret, cancel, accept=_READABLE_DAMAGE
            )
            listed = self._run(
                engine,
                "lt",
                path,
                secret,
                cancel,
                lambda data: parser.feed(decoder.decode(data)),
                accept=_READABLE_DAMAGE,
            )
            bare = names.result().stdout if parser.header_found else b""
        parser.feed(decoder.decode(b"", final=True))
        parsed = parser.finish()
        if not parsed.header_found:
            raise ArchiveError(ErrorKind.BAD_ARCHIVE, "not a RAR archive", 0)
        if listed.exit_code != 0 and not parsed.entries:
            raise ArchiveError(ErrorKind.BAD_ARCHIVE, "nothing readable", listed.exit_code)

        printed = bare.decode("utf-8", "surrogateescape").split("\n")[:-1]
        entries, warnings = self._verify(path, parsed, printed, cancel)
        if listed.exit_code != 0:
            warnings.insert(0, "the archive is damaged; the list may be incomplete")
        return ArchiveListing(
            archive=archive,
            format_name="RAR",
            entries=entries,
            solid=parsed.solid,
            locked=parsed.locked,
            recovery_record=parsed.recovery_record,
            headers_encrypted=parsed.headers_encrypted,
            volume=parsed.volume,
            warnings=warnings,
        )

    def _verify(
        self,
        path: Path,
        parsed: ParsedListing,
        printed: list[str],
        cancel: threading.Event | None,
    ) -> tuple[list[ArchiveEntry], list[str]]:
        entries = parsed.entries
        warnings = list(parsed.warnings)
        if printed != [entry.path for entry in entries]:
            warnings.append("the engine's two listings disagree; names may be forged")
        escaped = any(
            ESCAPE.search(e.path) or (e.link_target and ESCAPE.search(e.link_target))
            for e in entries
        )
        if not (warnings or escaped or parsed.unknown_fields):
            return entries, warnings
        names = None if parsed.headers_encrypted else read_names(path, cancel)
        if cancel is not None and cancel.is_set():
            raise ArchiveError(ErrorKind.CANCELLED)
        better = None if names is None else reconcile(entries, names)
        if better is not None:
            return better, []
        if escaped:
            warnings.append("some names may show control characters as \\x codes")
        if names is not None:
            warnings.append("a second reader found different entries")
        return entries, warnings

    @staticmethod
    def _reject_wildcard(path: Path) -> None:
        """rar expands * and ? in the archive name and has no way to escape them."""
        name = path.name
        if "*" not in name and "?" not in name:
            return
        pattern = name.replace("[", "[[]")
        if list(glob.glob(pattern, root_dir=path.parent, include_hidden=True)) != [name]:
            raise ArchiveError(ErrorKind.OPEN, "the file name matches other files as a wildcard")

    def _run(
        self,
        engine: RarEngine,
        command: str,
        path: Path,
        secret: bytes | None,
        cancel: threading.Event | None,
        on_stdout: Callable[[bytes], None] | None = None,
        accept: frozenset[int] = frozenset(),
    ) -> RunResult:
        argv = [
            str(engine.path),
            command,
            "-cfg-",
            "-idc",
            "-c-",
            "-p" if secret else "-p-",
            "--",
            str(path),
        ]
        try:
            result = run(
                argv,
                stdin=secret,
                cancel=cancel,
                on_stdout=on_stdout,
                env={"TZ": "UTC"},
            )
        except OSError as error:
            raise ArchiveError(ErrorKind.ENGINE_MISSING, str(error.strerror)) from error
        if result.cancelled:
            raise ArchiveError(ErrorKind.CANCELLED)
        if result.exit_code != 0 and result.exit_code not in accept:
            stderr = result.stderr.decode("utf-8", "replace")
            kind = error_kind(result.exit_code, stderr, secret is not None)
            detail = stderr.replace("Enter password (will not be echoed):", "").strip()
            if secret:
                detail = detail.replace(secret[:-1].decode(), "***")
            raise ArchiveError(kind, detail[-_DETAIL_LIMIT:], result.exit_code)
        return result
