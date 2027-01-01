"""A program of its own that reads and writes archives, confined by whoever starts it.

An archive is hostile, and libarchive is C code. So Day 41 never loads it into its own
process for this: it starts this file with ``python -I -S``, which is why nothing but
the standard library is imported here. See ADR 0011.

One JSON request comes on stdin, passwords included. JSON lines go out on stdout:
``e`` an entry, ``p`` progress, ``x`` trouble with one item, ``end`` or ``fail``.
"""

from __future__ import annotations

import bz2
import ctypes
import ctypes.util
import gzip
import importlib
import json
import lzma
import os
import stat
import struct
import sys
import time
import zipfile
import zlib
from collections.abc import Callable
from typing import IO, Any

_EOF, _OK, _WARN, _FAILED, _FATAL = 1, 0, -20, -25, -30
_ZIP, _RAW = 0x50000, 0x90000
_FAMILY = 0xFF0000
_BLOCK = 1 << 20
# After the end of a tar the rest is read, so that the checksum there is verified.
_TAIL = 64 * _BLOCK
# How long to unpack a single compressed file only to learn its size.
_PATIENCE = 3.0
_FORMATS = ("tar", "zip", "cpio", "cab", "lha", "iso9660", "ar", "xar", "raw")
# Not "all": some of libarchive's filters start other programs.
_FILTERS = ("bzip2", "compress", "gzip", "lzip", "lzma", "xz", "lz4", "zstd", "rpm")
# Restore times; refuse "..", absolute paths and going through links.
_TIME, _SAFE = 0x0004, 0x0100 | 0x0200 | 0x10000
# Leave out extended attributes, access lists, file flags and the search for holes.
_PLAIN_FILES = 0x0010 | 0x0020 | 0x0040 | 0x0080

_READER = ctypes.CFUNCTYPE(
    ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
)


class Failure(Exception):
    """The job as a whole failed. ``kind`` is the name of an ``ErrorKind``."""

    def __init__(self, kind: str, text: str = "") -> None:
        super().__init__(kind)
        self.kind = kind
        self.text = text


def say(key: str, value: object) -> None:
    sys.stdout.buffer.write(json.dumps({key: value}).encode() + b"\n")


class Progress:
    def __init__(self, total: int) -> None:
        self.total = max(total, 1)
        self._next = 0.0

    def __call__(self, done: int, name: str) -> None:
        now = time.monotonic()
        if now >= self._next:
            self._next = now + 0.1
            say("p", [min(done * 100 // self.total, 100), name])
            sys.stdout.buffer.flush()


def _library() -> ctypes.CDLL:
    try:
        return ctypes.CDLL("libarchive.so.13")
    except OSError:  # looking for another version starts programs, which is slow
        return ctypes.CDLL(ctypes.util.find_library("archive"))


def load() -> Any:
    pointer, text, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    wide = ctypes.c_int64
    size = ctypes.c_size_t
    signatures: dict[str, tuple[Any, list[Any]]] = {
        "archive_read_new": (pointer, []),
        "archive_read_add_passphrase": (number, [pointer, text]),
        "archive_read_set_options": (number, [pointer, text]),
        "archive_read_open_filename": (number, [pointer, text, size]),
        "archive_read_open": (number, [pointer, pointer, pointer, _READER, pointer]),
        "archive_read_next_header": (number, [pointer, pointer]),
        "archive_read_data_block": (number, [pointer, pointer, pointer, pointer]),
        "archive_read_data_skip": (number, [pointer]),
        "archive_read_free": (number, [pointer]),
        "archive_filter_bytes": (wide, [pointer, number]),
        "archive_filter_count": (number, [pointer]),
        "archive_filter_name": (text, [pointer, number]),
        "archive_format": (number, [pointer]),
        "archive_error_string": (text, [pointer]),
        "archive_entry_pathname": (text, [pointer]),
        "archive_entry_symlink": (text, [pointer]),
        "archive_entry_hardlink": (text, [pointer]),
        "archive_entry_mode": (ctypes.c_uint, [pointer]),
        "archive_entry_filetype": (ctypes.c_uint, [pointer]),
        "archive_entry_size": (wide, [pointer]),
        "archive_entry_size_is_set": (number, [pointer]),
        "archive_entry_mtime": (wide, [pointer]),
        "archive_entry_mtime_nsec": (ctypes.c_long, [pointer]),
        "archive_entry_mtime_is_set": (number, [pointer]),
        "archive_entry_is_data_encrypted": (number, [pointer]),
        "archive_entry_copy_pathname": (None, [pointer, text]),
        "archive_entry_copy_hardlink": (None, [pointer, text]),
        "archive_entry_copy_sourcepath": (None, [pointer, text]),
        "archive_entry_copy_uname": (None, [pointer, text]),
        "archive_entry_copy_gname": (None, [pointer, text]),
        "archive_entry_set_uid": (None, [pointer, wide]),
        "archive_entry_set_gid": (None, [pointer, wide]),
        "archive_entry_set_perm": (None, [pointer, ctypes.c_uint]),
        "archive_entry_new2": (pointer, [pointer]),
        "archive_entry_free": (None, [pointer]),
        "archive_read_disk_new": (pointer, []),
        "archive_read_disk_set_symlink_physical": (number, [pointer]),
        "archive_read_disk_set_symlink_logical": (number, [pointer]),
        "archive_read_disk_set_behavior": (number, [pointer, number]),
        "archive_read_disk_entry_from_file": (number, [pointer, pointer, number, pointer]),
        "archive_write_disk_new": (pointer, []),
        "archive_write_disk_set_options": (number, [pointer, number]),
        "archive_write_new": (pointer, []),
        "archive_write_set_format_zip": (number, [pointer]),
        "archive_write_set_format_pax_restricted": (number, [pointer]),
        "archive_write_set_format_pax": (number, [pointer]),
        "archive_write_set_options": (number, [pointer, text]),
        "archive_write_set_passphrase": (number, [pointer, text]),
        "archive_write_open_filename": (number, [pointer, text]),
        "archive_write_header": (number, [pointer, pointer]),
        "archive_write_data": (ctypes.c_ssize_t, [pointer, text, size]),
        "archive_write_data_block": (ctypes.c_ssize_t, [pointer, pointer, size, wide]),
        "archive_write_finish_entry": (number, [pointer]),
        "archive_write_close": (number, [pointer]),
        "archive_write_free": (number, [pointer]),
    }
    try:
        lib = _library()
        for name, (result, arguments) in signatures.items():
            function = getattr(lib, name)
            function.restype = result
            function.argtypes = arguments
    except (OSError, AttributeError):
        raise Failure("TOOL_MISSING", "libarchive") from None
    return lib


# Names


def tidy(name: str) -> str:
    """Without "./" and a final slash. ".." and a leading slash stay, to be seen."""
    parts = [part for part in name.split("/") if part not in ("", ".")]
    return ("/" if name.startswith("/") and parts else "") + "/".join(parts)


def place(path: str) -> str:
    """Where a stored name is put: everything up to the last ".." is dropped."""
    parts = path.split("/")
    if ".." in parts:
        parts = parts[len(parts) - parts[::-1].index("..") :]
    return "/".join(part for part in parts if part not in ("", "."))


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def decode(raw: bytes, is_zip: bool) -> str:
    """Old ZIP programs wrote names in the code page of DOS, without saying so."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437") if is_zip else raw.decode("utf-8", "surrogateescape")


def encode(name: str) -> bytes:
    return name.encode("utf-8", "surrogateescape")


def among(path: str, names: set[str]) -> bool:
    """True for a chosen path, and for everything below one."""
    while path:
        if path in names:
            return True
        path = path.rpartition("/")[0]
    return False


# Reading


def _unpacker(path: str) -> Any:
    """Python's own modules for the common compressions, since they verify the checksum
    at the end. libarchive ignores the one of gzip."""
    with open(path, "rb") as stream:
        head = stream.read(6)
    if head.startswith(b"\x1f\x8b"):
        return gzip.open(path, "rb")
    if head.startswith(b"BZh"):
        return bz2.open(path, "rb")
    if head.startswith(b"\xfd7zXZ\0"):
        return lzma.open(path, "rb")
    if head.startswith(b"\x28\xb5\x2f\xfd"):
        try:  # Python 3.14
            return importlib.import_module("compression.zstd").open(path, "rb")
        except ImportError:
            return None
    return None


class Reader:
    """The entries of an archive, one after the other."""

    def __init__(self, lib: Any, request: dict[str, Any]) -> None:
        self.lib = lib
        self.path = request["archive"]
        self.single = request.get("single", "data")
        self.has_password = bool(request.get("password"))
        self.total = os.stat(self.path).st_size
        # The caller takes the name from a fixed list: a comma would add options.
        self.encoding = request.get("encoding", "")
        self.foreign = False  # some name was not stored as UTF-8
        self.keep_root = False  # also hand over the folder "." of a tar
        self.trouble = ""
        self.lost = False  # an entry could not be read
        self.handle = lib.archive_read_new()
        for name in (*_FORMATS, *(("rar",) if request.get("rar4") else ())):
            getattr(lib, f"archive_read_support_format_{name}")(ctypes.c_void_p(self.handle))
        if self.encoding:
            option = f"hdrcharset={self.encoding}".encode()
            if lib.archive_read_set_options(self.handle, option) != _OK:
                raise self.failure("ENCODING")
        if self.has_password:
            lib.archive_read_add_passphrase(self.handle, request["password"].encode())
        self.entry = ctypes.c_void_p()
        self.unpacker = _unpacker(self.path)
        if self.unpacker is None:
            for name in _FILTERS:
                getattr(lib, f"archive_read_support_filter_{name}")(ctypes.c_void_p(self.handle))
            status = lib.archive_read_open_filename(self.handle, os.fsencode(self.path), _BLOCK)
        else:
            self._callback = _READER(self._read)
            status = lib.archive_read_open(self.handle, None, None, self._callback, None)
        if status < _WARN:
            raise self.failure("BAD_ARCHIVE")

    def _pull(self) -> bytes:
        try:
            return self.unpacker.read1(_BLOCK) if self.unpacker is not None else b""
        except (OSError, EOFError, zlib.error, lzma.LZMAError, ValueError) as error:
            self.trouble = str(error) or type(error).__name__
        except Exception as error:  # compression.zstd has a type of its own
            self.trouble = type(error).__name__
        return b""

    def _read(self, _: object, __: object, buffer: Any) -> int:
        self._block = self._pull()  # kept: libarchive reads it until the next call
        if self.trouble:
            return -1
        buffer[0] = ctypes.cast(ctypes.c_char_p(self._block), ctypes.c_void_p)
        return len(self._block)

    def finish(self) -> None:
        """Read the rest, where the checksum is."""
        left = _TAIL
        while self.unpacker is not None and not self.trouble and left > 0:
            block = self._pull()
            if not block:
                break
            left -= len(block)

    @property
    def done(self) -> int:
        if self.unpacker is None:
            return int(self.lib.archive_filter_bytes(self.handle, -1))
        inner = getattr(self.unpacker, "fileobj", None) or getattr(self.unpacker, "_fp", None)
        try:
            return int(inner.tell()) if inner is not None else 0
        except (OSError, ValueError):
            return 0

    def error(self) -> str:
        if self.trouble:
            return self.trouble
        text = self.lib.archive_error_string(self.handle)
        return text.decode("utf-8", "replace") if text else ""

    def failure(self, kind: str) -> Failure:
        return Failure(self.kind(kind), self.error())

    def kind(self, otherwise: str) -> str:
        text = self.error().lower()
        if "passphrase" in text:
            return "WRONG_PASSWORD" if self.has_password else "PASSWORD_REQUIRED"
        if "allocate" in text or "memory" in text:
            return "MEMORY"
        return otherwise

    def next(self) -> bool:
        """False at the end. Raises ``Failure`` where nothing more can be read."""
        while True:
            status = self.lib.archive_read_next_header(self.handle, ctypes.byref(self.entry))
            if status == _EOF:
                self.finish()
                if self.trouble:
                    raise self.failure("CHECKSUM")
                return False
            if status == _FATAL:
                raise self.failure("CHECKSUM" if self.trouble else "BAD_ARCHIVE")
            if status == _FAILED:
                say("x", [self.kind("BAD_ARCHIVE"), self.error()])
                self.lost = True
                continue
            family = self.lib.archive_format(self.handle) & _FAMILY
            self.is_zip, self.is_raw = family == _ZIP, family == _RAW
            packed = self.unpacker is not None or self.lib.archive_filter_count(self.handle) > 1
            if self.is_raw and not packed:
                raise Failure("BAD_ARCHIVE", "not an archive")
            raw = self.lib.archive_entry_pathname(self.entry)
            # libarchive gives no name, or a wrong one, for what it cannot convert.
            if self.encoding and (
                raw is None or (status == _WARN and "converted" in self.error().lower())
            ):
                raise Failure("ENCODING", f"a name cannot be read as {self.encoding}")
            raw = raw or b"?"
            if not self.is_raw and not _is_utf8(raw):
                self.foreign = True
            self.name = self.single if self.is_raw else tidy(decode(raw, self.is_zip))
            if self.name or self.keep_root:  # else the folder "." of a tar
                return True

    def link(self) -> tuple[str | None, str | None]:
        """The targets of a symbolic and of a hard link."""
        soft = self.lib.archive_entry_symlink(self.entry)
        hard = self.lib.archive_entry_hardlink(self.entry)
        return (
            decode(soft, self.is_zip) if soft else None,
            tidy(decode(hard, self.is_zip)) if hard else None,
        )

    def data(self, sink: Callable[[Any, int, int], None]) -> int:
        """Hand over every block. Returns libarchive's status at the end."""
        block, size, offset = ctypes.c_void_p(), ctypes.c_size_t(), ctypes.c_int64()
        while True:
            status: int = self.lib.archive_read_data_block(
                self.handle, ctypes.byref(block), ctypes.byref(size), ctypes.byref(offset)
            )
            if status not in (_OK, _WARN):
                return status
            sink(block, size.value, offset.value)

    def format_name(self) -> str:
        short = _FAMILIES.get(self.lib.archive_format(self.handle) & _FAMILY, "")
        with open(self.path, "rb") as stream:
            head = stream.read(8)
        packed = next((label for magic, label in _PACKED if head.startswith(magic)), "")
        if head.startswith(b"\xed\xab\xee\xdb"):
            return "RPM"
        return ".".join(part for part in (short, packed) if part) or "?"


_FAMILIES = {
    0x10000: "CPIO",
    0x30000: "TAR",
    0x40000: "ISO",
    _ZIP: "ZIP",
    0x70000: "AR",
    0xA0000: "XAR",
    0xB0000: "LHA",
    0xC0000: "CAB",
    0xD0000: "RAR4",  # only with a chosen code page (ADR 0013)
}
_PACKED = (
    (b"\x1f\x8b", "GZ"),
    (b"BZh", "BZ2"),
    (b"\xfd7zXZ\0", "XZ"),
    (b"\x28\xb5\x2f\xfd", "ZST"),
    (b"\x04\x22\x4d\x18", "LZ4"),
    (b"LZIP", "LZ"),
    (b"\x1f\x9d", "Z"),
    (b"\x5d\0\0", "LZMA"),
)


def _raw_name(info: zipfile.ZipInfo) -> bytes:
    return info.orig_filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437")


def _zip_name(info: zipfile.ZipInfo, encoding: str = "") -> str:
    raw = _raw_name(info)
    if encoding and not info.flag_bits & 0x800:
        try:
            return tidy(raw.decode(encoding))
        except UnicodeDecodeError:
            pass
    return tidy(decode(raw, True))


def _zip_facts(path: str) -> tuple[list[zipfile.ZipInfo], bytes]:
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.infolist(), archive.comment
    except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError, struct.error):
        return [], b""


def list_archive(lib: Any, request: dict[str, Any]) -> None:
    reader = Reader(lib, request)
    entries: list[list[Any]] = []
    warnings = []
    damaged = ""
    try:
        while reader.next():
            mode = lib.archive_entry_mode(reader.entry)
            size = 0
            if lib.archive_entry_size_is_set(reader.entry):
                size = lib.archive_entry_size(reader.entry)
            soft, hard = reader.link()
            mtime = None
            if lib.archive_entry_mtime_is_set(reader.entry):
                mtime = lib.archive_entry_mtime(reader.entry) * 1_000_000_000
                mtime += lib.archive_entry_mtime_nsec(reader.entry)
            packed = None
            if reader.is_raw:
                measured, packed = _measure(reader), reader.total
                mtime = os.stat(reader.path).st_mtime_ns
                size = measured or 0
                if measured is None:
                    warnings.append("size unknown")
            entries.append(
                [
                    reader.name,
                    stat.S_ISDIR(mode),
                    size,
                    mtime,
                    "" if reader.is_raw else stat.filemode(mode),
                    lib.archive_entry_is_data_encrypted(reader.entry) == 1,
                    soft if soft is not None else hard,
                    packed,
                    None,
                ]
            )
    except Failure as failure:
        if not entries or failure.kind in ("PASSWORD_REQUIRED", "ENCODING"):
            raise
        damaged = failure.text or "unreadable"
    comment = ""
    if reader.is_zip if entries else request.get("zip"):
        infos, raw = _zip_facts(reader.path)
        comment = decode(raw, True)
        # Only where both agree on every name, in some order.
        infos.sort(key=lambda info: info.header_offset)
        if [_zip_name(info, reader.encoding) for info in infos] == [e[0] for e in entries]:
            for entry, info in zip(entries, infos, strict=True):
                entry[7] = info.compress_size
                if not entry[1] and not entry[5]:
                    entry[8] = f"{info.CRC:08X}"
    for entry in entries:
        say("e", entry)
    if damaged:
        warnings.append(f"the archive is damaged: {damaged}")
    end = {"format": reader.format_name(), "comment": comment, "warnings": warnings}
    say("end", end | {"foreign": reader.foreign})


def _measure(reader: Reader) -> int | None:
    end = time.monotonic() + _PATIENCE
    size = 0

    class Enough(Exception):
        pass

    def count(_: object, length: int, offset: int) -> None:
        nonlocal size
        size = offset + length
        if time.monotonic() > end:
            raise Enough

    try:
        status = reader.data(count)
    except Enough:
        reader.unpacker = None  # nothing more is wanted from it
        return None
    if status != _EOF:
        raise reader.failure("CHECKSUM")
    return size


def extract(lib: Any, request: dict[str, Any]) -> None:
    """Into the working folder, which is private and empty. Or only test.

    ``limit_bytes`` and ``limit_entries`` bound what is written, whatever the headers
    claim. What was written until then is left for the caller to remove.
    """
    testing = request["do"] == "test"
    reader = Reader(lib, request)
    progress = Progress(reader.total)
    chosen = None if request.get("names") is None else {place(n) for n in request["names"]}
    disk = lib.archive_write_disk_new()
    lib.archive_write_disk_set_options(disk, _SAFE | (_TIME if request.get("times", True) else 0))
    done = 0
    limit_bytes, limit_entries = request.get("limit_bytes"), request.get("limit_entries")
    written = entries = 0
    opened = False  # some encrypted file came out: then the password is right
    try:
        while reader.next():
            name = reader.name
            target = place(name)
            if not target or (chosen is not None and not among(target, chosen)):
                lib.archive_read_data_skip(reader.handle)
                continue
            progress(reader.done, name)
            kind = lib.archive_entry_filetype(reader.entry)
            hard = reader.link()[1]
            if not testing:
                entries += 1
                if limit_entries is not None and entries > limit_entries:
                    raise Failure(
                        "LIMIT", "the archive holds more files than can be extracted here"
                    )
                if kind not in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK, 0):
                    say("x", ["WARNING", f"not extracted, a pipe, socket or device: {name}"])
                    continue
                if hard is not None:
                    source = place(hard)
                    if chosen is not None and not among(source, chosen):
                        say("x", ["CREATE", f"a link to {hard}, which was not chosen: {name}"])
                        continue
                    lib.archive_entry_copy_hardlink(reader.entry, encode(source))
                lib.archive_entry_copy_pathname(reader.entry, encode(target))
                mode = lib.archive_entry_mode(reader.entry) & 0o777
                lib.archive_entry_set_perm(reader.entry, mode)
                if lib.archive_write_header(disk, reader.entry) < _WARN:
                    _written(lib, disk, name)
                    continue

            def write(block: Any, size: int, offset: int, name: str = name) -> None:
                nonlocal written
                progress(reader.done, name)
                if testing:
                    return
                written += size
                if limit_bytes is not None and written > limit_bytes:
                    raise Failure("LIMIT", "the archive unpacks to more than the free space")
                if lib.archive_write_data_block(disk, block, size, offset) < _WARN:
                    raise Failure("WRITE", _text(lib, disk))

            status = _EOF
            if hard is None and kind in (stat.S_IFREG, 0):
                status = reader.data(write)
            elif testing and lib.archive_entry_size(reader.entry) > 0:
                status = reader.data(write)
            if not testing and lib.archive_write_finish_entry(disk) < _WARN:
                _written(lib, disk, name)
            if status == _EOF and not reader.trouble:
                done += not stat.S_ISDIR(kind)
                opened = opened or lib.archive_entry_is_data_encrypted(reader.entry) == 1
                continue
            problem = reader.failure("CHECKSUM")
            if problem.kind == "PASSWORD_REQUIRED" or (
                problem.kind == "WRONG_PASSWORD" and not opened
            ):
                raise problem
            say("x", [problem.kind, f"{problem.text}: {name}"])
            if not testing and not request.get("broken"):
                try:
                    os.unlink(target)
                except OSError:
                    pass
            if status == _FATAL:
                break
    except Failure as failure:
        if failure.kind != "CHECKSUM" and (not done or failure.kind != "BAD_ARCHIVE"):
            raise
        # What came before the damage is still worth having.
        say("x", [failure.kind, failure.text])
    lib.archive_write_close(disk)  # sets the times of the folders
    lib.archive_write_free(disk)
    say("end", {"done": done})


def _text(lib: Any, handle: Any) -> str:
    text = lib.archive_error_string(handle)
    return text.decode("utf-8", "replace") if text else ""


def _written(lib: Any, disk: Any, name: str) -> None:
    text = _text(lib, disk)
    if "No space" in text or "quota" in text:
        raise Failure("WRITE", text)
    say("x", ["CREATE", f"{text}: {name}"])


# Writing


def create(lib: Any, request: dict[str, Any]) -> None:
    """``items`` are pairs of a path and the name it gets, folders before contents."""
    writer = lib.archive_write_new()
    options: list[str] = request["options"]
    if request["format"] == "zip":
        lib.archive_write_set_format_zip(writer)
        if request.get("password"):
            options.append("zip:encryption=aes256")
            lib.archive_write_set_passphrase(writer, request["password"].encode())
    else:
        lib.archive_write_set_format_pax_restricted(writer)
        _add_filter(lib, writer, request["filter"])
    _open_writer(lib, writer, options, request["out"])
    progress = Progress(request["total"])
    done = _pack(lib, writer, request, progress, 0)
    _close_writer(lib, writer)
    say("end", {"done": done})


def _add_filter(lib: Any, writer: Any, name: str) -> None:
    if name:
        add = getattr(lib, f"archive_write_add_filter_{name}")
        if add(ctypes.c_void_p(writer)) != _OK:
            raise Failure("TOOL_MISSING", name)


def _open_writer(lib: Any, writer: Any, options: list[str], out: str) -> None:
    for option in options:
        # An older libarchive may not know "threads". Encryption is another matter.
        if lib.archive_write_set_options(writer, option.encode()) < _WARN:
            if "threads" not in option:
                raise Failure("USAGE", f"{option}: {_text(lib, writer)}")
    if lib.archive_write_open_filename(writer, encode(out)) < _WARN:
        raise Failure("CREATE", _text(lib, writer))


def _check(lib: Any, writer: Any, status: int) -> None:
    if status < _WARN:
        text = _text(lib, writer)
        raise Failure("ENCODING" if "ranslate" in text else "WRITE", text)


def _close_writer(lib: Any, writer: Any) -> None:
    _check(lib, writer, lib.archive_write_close(writer))
    lib.archive_write_free(writer)


def _pack(lib: Any, writer: Any, request: dict[str, Any], progress: Progress, written: int) -> int:
    """The files in ``items``, from disk. Returns how many were files."""
    disk = lib.archive_read_disk_new()
    follow = request.get("follow", False)
    if follow:
        lib.archive_read_disk_set_symlink_logical(disk)
    else:
        lib.archive_read_disk_set_symlink_physical(disk)
    lib.archive_read_disk_set_behavior(disk, _PLAIN_FILES)
    done = 0

    def check(status: int) -> None:
        _check(lib, writer, status)

    for path, name in request["items"]:
        entry = lib.archive_entry_new2(disk)
        stream = None
        try:
            info = os.stat(path) if follow else os.lstat(path)
            if stat.S_ISREG(info.st_mode):
                flags = os.O_RDONLY | (0 if follow else os.O_NOFOLLOW)
                stream = os.fdopen(os.open(path, flags), "rb", buffering=0)
            lib.archive_entry_copy_sourcepath(entry, encode(path))
            lib.archive_entry_copy_pathname(entry, encode(name))
            number = stream.fileno() if stream is not None else -1
            if lib.archive_read_disk_entry_from_file(disk, entry, number, None) < _WARN:
                raise OSError(0, _text(lib, disk))
        except OSError as error:
            say("x", ["OPEN", f"{error.strerror}: {path}"])
            lib.archive_entry_free(entry)
            continue
        # The user's name is nobody else's business, and the dialog says it is left out.
        lib.archive_entry_set_uid(entry, 0)
        lib.archive_entry_set_gid(entry, 0)
        lib.archive_entry_copy_uname(entry, None)
        lib.archive_entry_copy_gname(entry, None)
        size = lib.archive_entry_size(entry)
        check(lib.archive_write_header(writer, entry))
        if stream is not None:
            left = size
            with stream:
                while left > 0:
                    try:
                        block = stream.read(min(left, _BLOCK))
                    except OSError as error:
                        raise Failure("READ", f"{error.strerror}: {path}") from error
                    if not block:
                        break
                    if lib.archive_write_data(writer, block, len(block)) < 0:
                        check(_FATAL)
                    left -= len(block)
                    written += len(block)
                    progress(written, name)
                if left or stream.read(1):
                    say("x", ["READ", f"the file changed while it was read: {path}"])
        check(lib.archive_write_finish_entry(writer))
        lib.archive_entry_free(entry)
        done += not stat.S_ISDIR(info.st_mode)
    return done


# Rewriting a tar


def rewrite_tar(lib: Any, request: dict[str, Any]) -> None:
    """A new tar from the wanted entries of an old one, and files from disk after them.

    libarchive's own entry is handed to the writer, so that what it read of the mode,
    owner, times, links, extended attributes and access lists is written again.
    ``drop`` names what is left out, with everything below it; ``rename`` is a pair.
    """
    drop = set(request.get("drop") or [])
    old, new = request.get("rename") or (None, None)

    def moved(name: str) -> str | None:
        """The new name of what is renamed, as it was stored: "./" stays."""
        plain = tidy(name)
        if old is None or new is None or not (plain == old or plain.startswith(old + "/")):
            return None
        prefix = "./" if name.startswith("./") else ""
        return f"{prefix}{new}{plain[len(old) :]}"

    reader = Reader(lib, request)
    reader.keep_root = True
    writer = lib.archive_write_new()
    lib.archive_write_set_format_pax(writer)
    _add_filter(lib, writer, request["filter"])
    _open_writer(lib, writer, request["options"], request["out"])
    progress = Progress(reader.total + request.get("total", 0))
    zeros = bytes(_BLOCK)
    done = 0
    while reader.next():
        raw = lib.archive_entry_pathname(reader.entry)
        if raw is None:
            raise Failure("ENCODING", "a name cannot be read")
        if reader.name and among(reader.name, drop):
            continue
        stored = raw.decode("utf-8", "surrogateescape")
        name = moved(stored)
        if name is not None:
            lib.archive_entry_copy_pathname(reader.entry, encode(name))
        link = lib.archive_entry_hardlink(reader.entry)
        target = moved(link.decode("utf-8", "surrogateescape")) if link else None
        if target is not None:
            lib.archive_entry_copy_hardlink(reader.entry, encode(target))
        _check(lib, writer, lib.archive_write_header(writer, reader.entry))
        size = 0
        if lib.archive_entry_size_is_set(reader.entry):
            size = lib.archive_entry_size(reader.entry)
        if size > 0:
            position = 0

            def fill(end: int) -> None:
                """Holes of a sparse file are handed over as zeros."""
                nonlocal position
                while position < end:
                    length = min(end - position, _BLOCK)
                    if lib.archive_write_data(writer, zeros, length) < 0:
                        _check(lib, writer, _FATAL)
                    position += length

            def copy(block: Any, length: int, offset: int) -> None:
                nonlocal position
                progress(reader.done, reader.name)
                fill(offset)
                data = ctypes.string_at(block, length)
                if length and lib.archive_write_data(writer, data, length) < 0:
                    _check(lib, writer, _FATAL)
                position += length

            if reader.data(copy) != _EOF or reader.trouble:
                raise reader.failure("CHECKSUM")
            fill(size)
        _check(lib, writer, lib.archive_write_finish_entry(writer))
        done += 1
    if reader.lost:
        raise reader.failure("BAD_ARCHIVE")
    if request.get("items"):
        done += _pack(lib, writer, request, progress, reader.total)
    _close_writer(lib, writer)
    say("end", {"done": done})


def _without(extra: bytes, unwanted: set[int]) -> bytes:
    kept = b""
    while len(extra) >= 4:
        kind, size = struct.unpack("<HH", extra[:4])
        if kind not in unwanted:
            kept += extra[: 4 + size]
        extra = extra[4 + size :]
    return kept


_LIMIT = 0xFFFFFFFF


def change_zip(lib: Any, request: dict[str, Any]) -> None:
    """A new ZIP from the wanted parts of old ones, still compressed as they were.

    ``drop`` names what is left out of the first archive, with everything below it;
    ``rename`` is a pair. ``more`` is a ZIP whose files are added.
    """
    drop = set(request.get("drop") or [])
    old, new = request.get("rename") or (None, None)
    more = request.get("more")
    sources = [request["archive"], *([more] if more else [])]
    progress = Progress(sum(os.stat(path).st_size for path in sources))
    central = []
    seen = 0
    comment = b""
    with open(request["out"], "xb") as out:
        for number, path in enumerate(sources):
            try:
                archive = zipfile.ZipFile(path)
            except (zipfile.BadZipFile, ValueError, NotImplementedError) as error:
                raise Failure("BAD_ARCHIVE", str(error)) from error
            with archive, open(path, "rb") as stream:
                comment = comment or archive.comment
                for info in sorted(archive.infolist(), key=lambda i: i.header_offset):
                    raw, name = _raw_name(info), _zip_name(info)
                    flags, gone = info.flag_bits, set()
                    if number == 0:
                        if name and among(name, drop):
                            continue
                        if (
                            old is not None
                            and new is not None
                            and (name == old or name.startswith(old + "/"))
                        ):
                            name = new + name[len(old) :]
                            raw = name.encode() + (b"/" if info.is_dir() else b"")
                            flags |= 0x800
                            gone = {0x7075}  # the old name once more
                    stream.seek(info.header_offset)
                    header = stream.read(30)
                    if len(header) != 30 or not header.startswith(b"PK\x03\x04"):
                        raise Failure("BAD_ARCHIVE", f"no header: {name}")
                    skip, length = struct.unpack("<HH", header[26:])
                    stream.seek(skip, 1)
                    local = _without(stream.read(length), gone | {1})
                    central.append((info, raw, flags, _without(info.extra, gone | {1}), out.tell()))
                    _copy(info, raw, flags, local, stream, out, lambda n: progress(seen + n, name))  # noqa: B023
                    seen += info.compress_size
        if request.get("comment") is not None:
            comment = request["comment"].encode()
        if len(comment) > 0xFFFF:
            raise Failure("USAGE", "the comment is too long for a ZIP archive")
        _directory(out, central, comment)
    say("end", {"done": len(central)})


def _copy(
    info: zipfile.ZipInfo,
    raw: bytes,
    flags: int,
    extra: bytes,
    stream: IO[bytes],
    out: IO[bytes],
    progress: Callable[[int], None],
) -> None:
    big = max(info.file_size, info.compress_size) >= _LIMIT
    # With this flag the sizes follow the data. It has to stay: old encryption uses it.
    later = bool(flags & 8)
    crc, packed, size = (0, 0, 0) if later else (info.CRC, info.compress_size, info.file_size)
    if big:
        extra = struct.pack("<HHQQ", 1, 16, size, packed) + extra
        packed = size = _LIMIT
    date, clock = _dos_time(info)
    needed = max(info.extract_version, 45) if big else info.extract_version
    out.write(
        struct.pack(
            "<4sHHHHHIIIHH",
            b"PK\x03\x04",
            needed,
            flags,
            info.compress_type,
            clock,
            date,
            crc,
            packed,
            size,
            len(raw),
            len(extra),
        )
    )
    out.write(raw + extra)
    left = info.compress_size
    while left > 0:
        block = stream.read(min(left, _BLOCK))
        if not block:
            raise Failure("BAD_ARCHIVE", "the archive ends too early")
        out.write(block)
        left -= len(block)
        progress(info.compress_size - left)
    if later:
        form = "<4sIQQ" if big else "<4sIII"
        out.write(struct.pack(form, b"PK\x07\x08", info.CRC, info.compress_size, info.file_size))


def _dos_time(info: zipfile.ZipInfo) -> tuple[int, int]:
    year, month, day, hour, minute, second = info.date_time
    return (year - 1980) << 9 | month << 5 | day, hour << 11 | minute << 5 | second // 2


def _directory(
    out: IO[bytes],
    central: list[tuple[zipfile.ZipInfo, bytes, int, bytes, int]],
    comment: bytes,
) -> None:
    start = out.tell()
    for info, raw, flags, extra, offset in central:
        wide = [n for n in (info.file_size, info.compress_size, offset) if n >= _LIMIT]
        if wide:
            extra = struct.pack(f"<HH{len(wide)}Q", 1, 8 * len(wide), *wide) + extra
        date, clock = _dos_time(info)
        out.write(
            struct.pack(
                "<4sBBHHHHHIIIHHHHHII",
                b"PK\x01\x02",
                info.create_version,
                info.create_system,
                max(info.extract_version, 45) if wide else info.extract_version,
                flags,
                info.compress_type,
                clock,
                date,
                info.CRC,
                min(info.compress_size, _LIMIT),
                min(info.file_size, _LIMIT),
                len(raw),
                len(extra),
                len(info.comment),
                0,
                info.internal_attr,
                info.external_attr,
                min(offset, _LIMIT),
            )
        )
        out.write(raw + extra + info.comment)
    size, count = out.tell() - start, len(central)
    if count >= 0xFFFF or start >= _LIMIT or size >= _LIMIT:
        end = out.tell()
        out.write(
            struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, count, count, size, start)
        )
        out.write(struct.pack("<4sIQI", b"PK\x06\x07", 0, end, 1))
    short = min(count, 0xFFFF)
    out.write(
        struct.pack(
            "<4sHHHHIIH",
            b"PK\x05\x06",
            0,
            0,
            short,
            short,
            min(size, _LIMIT),
            min(start, _LIMIT),
            len(comment),
        )
    )
    out.write(comment)


_JOBS = {
    "list": list_archive,
    "test": extract,
    "extract": extract,
    "create": create,
    "change": change_zip,
    "rewrite": rewrite_tar,
}


def main() -> int:
    request = json.loads(sys.stdin.buffer.read())
    try:
        _JOBS[request["do"]](load(), request)
    except Failure as failure:
        say("fail", [failure.kind, failure.text])
    except OSError as error:
        say("fail", ["WRITE" if error.errno in (28, 122) else "READ", error.strerror or ""])
    except MemoryError:
        say("fail", ["MEMORY", ""])
    except Exception as error:  # only the type: the text could quote the request
        say("fail", ["UNKNOWN", type(error).__name__])
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
