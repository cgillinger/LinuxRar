"""Start a program that can only reach the files it needs, with Linux Landlock.

A Landlock domain belongs to a thread and is inherited by what it starts. So a
thread is confined, starts the program and ends; the rest of Day 41 is untouched.
"""

from __future__ import annotations

import ctypes
import os
import struct
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

_CREATE, _ADD, _RESTRICT = 444, 445, 446  # the same numbers on every architecture
_NO_NEW_PRIVS = 38
# From linux/landlock.h: execute, read file, read directory.
_READ = 1 << 0 | 1 << 2 | 1 << 3
# The rights that make sense for a single file: those, write and truncate.
_ON_FILE = 1 << 0 | 1 << 1 | 1 << 2 | 1 << 14
# Before 3 (Linux 6.2) files elsewhere could still be emptied.
_OLDEST = 3
# What any confined program needs to read in order to start.
SYSTEM_PATHS = ("/usr", "/lib", "/lib64", "/bin", "/etc", "/nix", "/run/systemd/userdb")


@dataclass(frozen=True, slots=True)
class Limits:
    """Everything below these paths. Writing includes reading. Missing ones are skipped."""

    read: tuple[str, ...] = ()
    write: tuple[str, ...] = ()


_libc = ctypes.CDLL(None, use_errno=True)


def _call(number: int, *args: object) -> int:
    result: int = _libc.syscall(ctypes.c_long(number), *args)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


@cache
def version() -> int:
    """0 where the kernel has no Landlock, or has it turned off."""
    try:
        return _call(_CREATE, None, ctypes.c_size_t(0), ctypes.c_uint(1))
    except OSError:
        return 0


def supported() -> bool:
    return version() >= _OLDEST


def _confine(limits: Limits) -> None:
    abi = version()
    every = (1 << (16 if abi >= 5 else 15)) - 1
    # Without rules for them: no TCP, and no signals or abstract sockets to others.
    rules = struct.pack("QQQ", every, 3 if abi >= 4 else 0, 3 if abi >= 6 else 0)
    ruleset = _call(_CREATE, rules, ctypes.c_size_t(len(rules)), ctypes.c_uint(0))
    try:
        for paths, rights in ((limits.read, _READ), (limits.write, every)):
            for path in paths:
                try:
                    handle = os.open(path, os.O_PATH | os.O_CLOEXEC)
                except OSError:
                    continue
                try:
                    allowed = rights if os.path.isdir(path) else rights & _ON_FILE
                    rule = struct.pack("=Qi", allowed, handle)
                    _call(_ADD, ctypes.c_int(ruleset), ctypes.c_int(1), rule, ctypes.c_uint(0))
                finally:
                    os.close(handle)
        one, zero = ctypes.c_ulong(1), ctypes.c_ulong(0)
        _libc.prctl(ctypes.c_int(_NO_NEW_PRIVS), one, zero, zero, zero)
        _call(_RESTRICT, ctypes.c_int(ruleset), ctypes.c_uint(0))
    finally:
        os.close(ruleset)


def confined[T](start: Callable[[], T], limits: Limits) -> T:
    """The result of ``start``, run in a confined thread. Unconfined on an old kernel."""
    if not supported():
        return start()
    results: list[T] = []
    errors: list[BaseException] = []

    def work() -> None:
        try:
            _confine(limits)
            results.append(start())
        except BaseException as error:  # handed to the caller below
            errors.append(error)

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    if errors:
        raise errors[0]
    return results[0]
