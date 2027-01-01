"""Reads a small packed file in this process, for a search in many of them. No Qt here.

Only the standard library unpacks, and nothing is written. Whatever is not surely one
packed file that the libarchive worker would show as such raises, and the caller then
asks the worker, which also tells what is wrong with it.
"""

from __future__ import annotations

import bz2
import gzip
import importlib
import lzma
import os
import stat
from collections.abc import Callable, Iterator
from typing import IO, Any

from day41.core.formats import stem

PACKED_LIMIT = 16 * 1024**2
# Lower than any room there is to unpack into, and nothing is written to disk here.
UNPACKED_LIMIT = 256 * 1024**2
_CHUNK = 1024 * 1024
# liblzma allocates the dictionary an .xz header asks for, up to gigabytes; LZMAFile
# sets no limit, so .xz goes through a decompressor that does.
XZ_MEMLIMIT = UNPACKED_LIMIT
_MAGIC = {
    ".gz": b"\x1f\x8b",
    ".bz2": b"BZh",
    ".xz": b"\xfd7zXZ\0",
    ".zst": b"\x28\xb5\x2f\xfd",
}
# How the formats start that the worker shows the entries of (a program may hold one).
_ARCHIVES = (
    *(b"PK", b"MZ", b"\x7fELF", b"0707", b"\xc7\x71", b"\x71\xc7"),
    *(b"MSCF", b"!<arch>", b"xar!"),
)


class NotQuick(Exception):
    """Not to be read here."""


def inner_name(name: str) -> str | None:
    """The name of what ``name`` holds, where it can be read here."""
    single = stem(name)
    if os.path.splitext(name)[1].lower() not in _MAGIC or not single.strip("."):
        return None
    return single


def _is_archive(head: bytes) -> bool:
    """Generous: a wrong yes only costs time, a wrong no would change what is found."""
    if head.startswith(_ARCHIVES) or head[2:4] in (b"-l", b"-p"):  # the last is LHA
        return True
    if head[32769:32774] == b"CD001":
        return True
    block = head[:512]
    if len(block) < 512:
        return False
    if not any(block) or block[257:262] == b"ustar":
        return True
    try:
        stated = int(block[148:156].strip(b" \0") or b"-", 8)
    except ValueError:
        return False
    rest = block[:148] + block[156:]
    unsigned = sum(rest) + 8 * 32
    return stated in (unsigned, unsigned - 256 * sum(byte > 127 for byte in rest))


class _Limited:
    """Reads through decompressors, which can carry a memory limit; a file object
    cannot. Streams one after another are read as LZMAFile reads them; truncated
    input is an error, so the worker handles it as it handles everything else."""

    def __init__(self, stream: IO[bytes], make: Callable[[], Any]) -> None:
        self._stream, self._make = stream, make
        self._decompressor = make()

    def read(self, size: int) -> bytes:
        out = b""
        while len(out) < size:
            decompressor = self._decompressor
            if decompressor.eof:
                rest = decompressor.unused_data or self._stream.read(_CHUNK)
                if not rest:
                    break
                self._decompressor = decompressor = self._make()
                out += decompressor.decompress(rest, size - len(out))
                continue
            raw = b""
            if decompressor.needs_input:
                raw = self._stream.read(_CHUNK)
                if not raw:
                    raise EOFError("truncated")
            out += decompressor.decompress(raw, size - len(out))
        return out

    def __enter__(self) -> _Limited:
        return self

    def __exit__(self, *_: object) -> None:
        return None


def _unpacker(suffix: str, stream: IO[bytes]) -> Any:
    if suffix == ".gz":
        return gzip.GzipFile(fileobj=stream)
    if suffix == ".bz2":
        return bz2.BZ2File(stream)
    if suffix == ".xz":
        return _Limited(stream, lambda: lzma.LZMADecompressor(memlimit=XZ_MEMLIMIT))
    return importlib.import_module("compression.zstd").ZstdFile(stream)  # Python 3.14


def chunks(path: str) -> Iterator[bytes]:
    """The unpacked bytes. What was yielded counts only if the end is reached: any
    exception, also from a checksum at the very end, means "ask the worker"."""
    suffix = os.path.splitext(path)[1].lower()
    magic = _MAGIC.get(suffix)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > PACKED_LIMIT:
            raise NotQuick("not a small file")
        if magic is None or stream.read(len(magic)) != magic:
            raise NotQuick("not what its name says")
        stream.seek(0)
        with _unpacker(suffix, stream) as unpacked:
            head = unpacked.read(_CHUNK)
            if not head or _is_archive(head):
                raise NotQuick("empty, or an archive inside")
            size = 0
            while head:
                size += len(head)
                if size > UNPACKED_LIMIT:
                    raise NotQuick("too large")
                yield head
                head = unpacked.read(_CHUNK)
