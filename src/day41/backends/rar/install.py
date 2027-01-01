"""Install the package that the user has downloaded from RARLAB (ADR 0008).

Day 41 downloads nothing itself. Nothing is installed before the user has accepted
the license in the package.
"""

from __future__ import annotations

import hashlib
import io
import os
import platform
import shutil
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from day41.backends.rar.engine import locate, private_folder
from day41.core.models import ArchiveError

PAGE = "https://www.rarlab.com/download.htm"
PATTERN = "rarlinux-*.tar.gz"
# Packages fetched over HTTPS from RARLAB and checked by us. Others work, but the
# user is told that we do not know them.
KNOWN = frozenset({"34831e28e6171ec02c2c099d84062740160835db0b81c9a4935d472163bfa3da"})  # 7.30
_PACKAGE_LIMIT = 20 * 1024 * 1024
_CONTENT_LIMIT = 100 * 1024 * 1024
_NEEDED = ("rar/rar", "rar/unrar", "rar/license.txt")


class InstallError(Exception):
    pass


class DoesNotRun(InstallError):
    """The package holds a rar for another kind of computer, or a broken one."""


@dataclass(frozen=True)
class Package:
    path: Path
    license: str
    known: bool
    data: bytes = field(repr=False)


class RarInstaller:
    @property
    def folder(self) -> Path:
        return private_folder()

    def supported(self) -> bool:
        """An engine chosen with DAY41_RAR is never replaced by another."""
        return platform.machine() == "x86_64" and not os.environ.get("DAY41_RAR")

    def missing(self) -> bool:
        """Neither rar nor unrar can be used."""
        try:
            locate()
        except ArchiveError:
            return True
        return False

    def find(self, folder: Path) -> Package | None:
        """Blocking. The newest complete package in ``folder``."""
        found = []
        for path in folder.glob(PATTERN):
            try:
                found.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue
        for _, path in sorted(found, reverse=True):
            try:
                return self.read(path)
            except InstallError:  # still being downloaded, or something else
                continue
        return None

    def read(self, path: Path) -> Package:
        """Blocking. Raises ``InstallError`` if this is not a whole RAR package."""
        try:
            if not path.is_file():
                raise InstallError("not a file")
            with path.open("rb") as stream:
                data = stream.read(_PACKAGE_LIMIT + 1)
            if len(data) > _PACKAGE_LIMIT:
                raise InstallError("too large")
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as content:
                total, files = 0, set()
                for member in content:
                    total += member.size
                    if total > _CONTENT_LIMIT:
                        raise InstallError("too large")
                    if member.isreg():
                        files.add(member.name)
                    elif not member.isdir():
                        raise InstallError("unexpected content")
                if not files.issuperset(_NEEDED):
                    raise InstallError("not RAR for Linux")
                text = content.extractfile("rar/license.txt")
                terms = text.read() if text is not None else b""
        except (OSError, EOFError, tarfile.TarError) as error:
            raise InstallError(str(error)) from error
        known = hashlib.sha256(data).hexdigest() in KNOWN
        return Package(path, terms.decode("utf-8", "replace"), known, data)

    def install(self, package: Package) -> None:
        """Blocking. The whole package, unmodified, in a folder of our own."""
        target = self.folder
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".rar-", dir=target.parent) as stage:
                with tarfile.open(fileobj=io.BytesIO(package.data)) as content:
                    content.extractall(stage, filter="data")
                new = Path(stage, "rar")
                locate(new / "rar")  # it must run here before it replaces anything
                if target.exists():
                    shutil.rmtree(target)
                new.rename(target)
        except ArchiveError as error:
            raise DoesNotRun(error.detail) from error
        except (OSError, tarfile.TarError) as error:
            raise InstallError(str(error)) from error
