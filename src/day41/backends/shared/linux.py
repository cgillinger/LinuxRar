"""The extra file of ADR 0007: collecting, strict reading and restoring.

On the way in it is hostile: anything unexpected rejects the whole file, only
``user.*`` and POSIX access lists are ever set, and only on a regular file or
folder that the running job wrote, reached by descriptor without following links.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import stat
import struct
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from day41.core.metadata import has_holes

LIMIT = 4 * 1024 * 1024
_ACL_KEYS = {
    "acl_access": "system.posix_acl_access",
    "acl_default": "system.posix_acl_default",
}
_VALUE_LIMIT = 65536
_KEEP_SIZE, _PUNCH_HOLE = 1, 2
_CHUNK = 65536

Record = dict[str, Any]


def _attribute_names(path: str | int) -> list[str]:
    follow = {} if isinstance(path, int) else {"follow_symlinks": False}
    try:
        return os.listxattr(path, **follow)
    except OSError:
        return []


def collect(path: str) -> Record:
    """What a plain archive would lose for this file or folder. Links have nothing."""
    try:
        info = os.lstat(path)
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            return {}
        record: Record = {}
        names = _attribute_names(path)
        attributes = {}
        for name in names:
            if name.startswith("user."):
                value = os.getxattr(path, name, follow_symlinks=False)
                attributes[name] = base64.b64encode(value).decode()
        if attributes:
            record["attributes"] = attributes
        for key, name in _ACL_KEYS.items():
            if name in names:
                value = os.getxattr(path, name, follow_symlinks=False)
                record[key] = base64.b64encode(value).decode()
        if has_holes(path, info):
            record["sparse"] = True
    except OSError:
        return {}
    return record


def encode(items: dict[str, Record]) -> bytes:
    return json.dumps({"day41": 1, "items": items}, sort_keys=True).encode()


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("duplicate key")
    return found


def _value(text: Any) -> bytes:
    if not isinstance(text, str):
        raise ValueError("value is not text")
    value = base64.b64decode(text, validate=True)
    if len(value) > _VALUE_LIMIT:
        raise ValueError("value too large")
    return value


def _check_acl(value: bytes) -> None:
    """Version 2, then entries of tag, permissions and id."""
    if len(value) < 4 or (len(value) - 4) % 8 or struct.unpack_from("<I", value)[0] != 2:
        raise ValueError("not an access list")
    for tag, permissions, _ in struct.iter_unpack("<HHI", value[4:]):
        if tag not in (1, 2, 4, 8, 16, 32) or permissions > 7:
            raise ValueError("not an access list")


def _check(path: str, record: Any) -> None:
    if any(part in ("", ".", "..") for part in path.split("/")) or "\0" in path:
        raise ValueError("unsafe path")
    if not isinstance(record, dict) or set(record) - {"attributes", "sparse", *_ACL_KEYS}:
        raise ValueError("unknown field")
    if not isinstance(record.get("sparse", False), bool):
        raise ValueError("sparse is not a flag")
    attributes = record.get("attributes", {})
    if not isinstance(attributes, dict):
        raise ValueError("attributes is not a table")
    for name, value in attributes.items():
        if not name.startswith("user.") or "\0" in name or len(name.encode()) > 255:
            raise ValueError("attribute outside user.*")
        _value(value)
    for key in _ACL_KEYS:
        if key in record:
            _check_acl(_value(record[key]))


def read(path: Path) -> dict[str, Record] | None:
    """The items, or ``None`` if this is not a well-formed extra file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            return None
        document = json.loads(data, object_pairs_hook=_no_duplicates)
        if (
            not isinstance(document, dict)
            or set(document) != {"day41", "items"}
            or document["day41"] != 1
            or not isinstance(document["items"], dict)
        ):
            return None
        for name, record in document["items"].items():
            _check(name, record)
    except (OSError, ValueError, RecursionError):
        return None
    return dict(document["items"])


def _punch_holes(fd: int, size: int) -> None:
    """Free the blocks that hold only zeros. What is read back does not change."""
    fallocate = ctypes.CDLL(None, use_errno=True).fallocate
    fallocate.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int64, ctypes.c_int64]
    for offset in range(0, size, _CHUNK):
        block = os.pread(fd, _CHUNK, offset)
        if block and block.count(0) == len(block):
            fallocate(fd, _KEEP_SIZE | _PUNCH_HOLE, offset, len(block))


def apply(fd: int, record: Record) -> list[str]:
    """Set on an open file or folder. Returns what could not be done."""
    failed: list[str] = []
    info = os.fstat(fd)
    mode = stat.S_IMODE(info.st_mode)
    # Changing needs write permission, which the restored mode may not give.
    os.fchmod(fd, mode | stat.S_IWUSR)
    try:
        if record.get("sparse") and stat.S_ISREG(info.st_mode):
            writer = os.open(f"/proc/self/fd/{fd}", os.O_RDWR)
            try:
                _punch_holes(writer, info.st_size)
            finally:
                os.close(writer)
            os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))
        for name, value in record.get("attributes", {}).items():
            try:
                os.setxattr(fd, name, _value(value))
            except OSError as error:
                failed.append(f"attribute: {error.strerror}")
    finally:
        os.fchmod(fd, mode)
    # Last: an access list carries its own permission bits.
    for key, name in _ACL_KEYS.items():
        if key in record:
            try:
                os.setxattr(fd, name, _value(record[key]))
            except OSError as error:
                failed.append(f"access list: {error.strerror}")
    return failed


def renamed(items: dict[str, Record], old: str, new: str) -> dict[str, Record]:
    return {
        (new + name[len(old) :] if name == old or name.startswith(old + "/") else name): record
        for name, record in items.items()
    }


def without(items: dict[str, Record], gone: Iterable[str]) -> dict[str, Record]:
    removed = tuple(gone)
    return {
        name: record
        for name, record in items.items()
        if not any(name == entry or name.startswith(entry + "/") for entry in removed)
    }
