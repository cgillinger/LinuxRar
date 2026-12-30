"""Read RAR5 names through libarchive, as a second opinion on ``rar``'s text output."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import threading
from dataclasses import dataclass
from pathlib import Path

_OK = 0
_EOF = 1
_DIRECTORY = 0o040000
_TYPE_MASK = 0o170000


@dataclass(frozen=True, slots=True)
class NamedEntry:
    path: str
    is_dir: bool
    size: int | None
    link_target: str | None


def _load() -> ctypes.CDLL | None:
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("archive") or "libarchive.so.13")
        pointer, text = ctypes.c_void_p, ctypes.c_char_p
        signatures: tuple[tuple[str, type | None, list[type]], ...] = (
            ("archive_read_new", pointer, []),
            ("archive_read_support_format_rar5", ctypes.c_int, [pointer]),
            ("archive_read_open_filename", ctypes.c_int, [pointer, text, ctypes.c_size_t]),
            (
                "archive_read_next_header",
                ctypes.c_int,
                [pointer, ctypes.POINTER(ctypes.c_void_p)],
            ),
            ("archive_read_free", ctypes.c_int, [pointer]),
            ("archive_entry_pathname_utf8", text, [pointer]),
            ("archive_entry_symlink_utf8", text, [pointer]),
            ("archive_entry_hardlink_utf8", text, [pointer]),
            ("archive_entry_filetype", ctypes.c_uint, [pointer]),
            ("archive_entry_size", ctypes.c_int64, [pointer]),
            ("archive_entry_size_is_set", ctypes.c_int, [pointer]),
        )
        for name, restype, argtypes in signatures:
            function = getattr(lib, name)
            function.restype = restype
            function.argtypes = argtypes
    except (OSError, AttributeError):
        return None
    return lib


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def read_names(archive: Path, cancel: threading.Event | None = None) -> list[NamedEntry] | None:
    """All entries in stored order, or ``None`` if libarchive cannot read them all."""
    lib = _load()
    if lib is None:
        return None
    handle = lib.archive_read_new()
    if not handle:
        return None
    try:
        if lib.archive_read_support_format_rar5(handle) != _OK:
            return None
        if lib.archive_read_open_filename(handle, os.fsencode(archive), 65536) != _OK:
            return None
        entries: list[NamedEntry] = []
        entry = ctypes.c_void_p()
        while True:
            if cancel is not None and cancel.is_set():
                return None
            status = lib.archive_read_next_header(handle, ctypes.byref(entry))
            if status == _EOF:
                return entries
            if status != _OK:
                return None
            path = lib.archive_entry_pathname_utf8(entry)
            if path is None:
                return None
            target = lib.archive_entry_symlink_utf8(entry) or lib.archive_entry_hardlink_utf8(entry)
            entries.append(
                NamedEntry(
                    path=_decode(path),
                    is_dir=lib.archive_entry_filetype(entry) & _TYPE_MASK == _DIRECTORY,
                    size=lib.archive_entry_size(entry)
                    if lib.archive_entry_size_is_set(entry)
                    else None,
                    link_target=None if target is None else _decode(target),
                )
            )
    finally:
        lib.archive_read_free(handle)
