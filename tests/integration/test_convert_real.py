"""Convert archives with the real engines."""

import os
import shutil
from pathlib import Path

import pytest

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar.backend import RarBackend
from day41.backends.rar.engine import locate
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.backends.shared.convert import convert
from day41.core.convert import Converted, ConvertOptions
from day41.core.formats import RAR, SEVEN_ZIP, TAR_GZ, ZIP, Format
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    CreateOptions,
    ExtractOptions,
    JobControl,
    Overwrite,
    Progress,
)

pytestmark = pytest.mark.engine

PASSWORD = "hemligt lösenord 9Q"
COMMENT = "En kommentar\nå ä ö"


def quiet(_: Progress) -> None:
    pass


@pytest.fixture
def backend() -> Backends:
    try:
        engine = locate()
    except ArchiveError as error:
        pytest.skip(f"no RAR engine: {error.detail}")
    if not engine.can_write:
        pytest.skip("only unrar found; these tests need rar")
    if not (shutil.which("7z") or shutil.which("7zz")):
        pytest.skip("7z is not installed")
    return Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    top = tmp_path / "in"
    (top / "mapp å" / "tom").mkdir(parents=True)
    (top / "mapp å" / "ä.txt").write_text("hej\n" * 500)
    (top / "mapp å" / "b.bin").write_bytes(os.urandom(100_000))
    (top / "mapp å" / "link").symlink_to("ä.txt")
    (top / ".hidden").write_text("h")
    return top


def picture(folder: Path) -> dict[str, object]:
    found: dict[str, object] = {}
    for path in sorted(folder.rglob("*")):
        name = str(path.relative_to(folder))
        if path.is_symlink():
            found[name] = "-> " + os.readlink(path)
        else:
            found[name] = path.read_bytes() if path.is_file() else "folder"
    return found


def make(backend: Backends, archive: Path, tree: Path, **options: object) -> Path:
    wanted = CreateOptions(archive, sorted(tree.iterdir()), **options)  # type: ignore[arg-type]
    backend.create(wanted, quiet, JobControl())
    return archive


def turn(
    backend: Backends,
    source: Path,
    target: Format,
    password: str | None = None,
    control: JobControl | None = None,
    progress=quiet,  # type: ignore[no-untyped-def]
    **options: object,
) -> Converted:
    return convert(
        backend,
        source,
        [source],
        ConvertOptions(target, **options),  # type: ignore[arg-type]
        password,
        progress,
        control or JobControl(),
        lambda _: None,
        trash=to_bin,
    )


def to_bin(paths: list[Path]) -> list[str]:
    """Stands in for the desktop's trash: a folder beside the files."""
    for path in paths:
        (path.parent / "bin").mkdir(exist_ok=True)
        path.rename(path.parent / "bin" / path.name)
    return []


def unpacked(
    backend: Backends, archive: Path, to: Path, password: str | None = None
) -> dict[str, object]:
    wanted = ExtractOptions(archive, to, password=password, overwrite=Overwrite.REPLACE)
    backend.extract(wanted, quiet, JobControl(), lambda _: None)
    return picture(to)


def test_round_trip(backend: Backends, tree: Path, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    first = make(backend, work / "a.rar", tree, comment=COMMENT)
    as_zip = turn(backend, first, ZIP)
    as_7z = turn(backend, as_zip.target, SEVEN_ZIP, solid=True)
    again = turn(backend, as_7z.target, RAR, recovery=True, level=5)
    assert [c.target.name for c in (as_zip, as_7z, again)] == ["a.zip", "a.7z", "a(1).rar"]
    assert [c.problems for c in (as_zip, as_7z, again)] == [[], [], []]
    assert unpacked(backend, again.target, tmp_path / "out") == picture(tree)
    assert backend.list_archive(as_zip.target).comment.rstrip() == COMMENT
    assert as_7z.comment_dropped and not as_zip.comment_dropped
    assert backend.list_archive(again.target).recovery_record
    assert sorted(p.name for p in work.iterdir()) == ["a(1).rar", "a.7z", "a.rar", "a.zip"]


def test_comment_into_rar(backend: Backends, tree: Path, tmp_path: Path) -> None:
    first = make(backend, tmp_path / "c.zip", tree, comment=COMMENT)
    done = turn(backend, first, RAR)
    assert backend.list_archive(done.target).comment.rstrip() == COMMENT


def test_encrypted_source(backend: Backends, tree: Path, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    for encrypt_names in (False, True):
        source = make(
            backend,
            work / f"s{int(encrypt_names)}.rar",
            tree,
            password=PASSWORD,
            encrypt_names=encrypt_names,
        )
        for given, kind in (
            (None, ErrorKind.PASSWORD_REQUIRED),
            ("fel", ErrorKind.WRONG_PASSWORD),
        ):
            with pytest.raises(ArchiveError) as caught:
                turn(backend, source, ZIP, given)
            assert caught.value.kind is kind
        done = turn(backend, source, ZIP, PASSWORD)
        assert done.unencrypted and not done.problems
        assert not any(e.encrypted for e in backend.list_archive(done.target).entries)
    assert sorted(p.name for p in work.iterdir()) == ["s0.rar", "s0.zip", "s1.rar", "s1.zip"]


def test_original_trashed_only_when_asked(backend: Backends, tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    source = make(backend, tmp_path / "a.rar", tree)
    done = turn(backend, source, TAR_GZ, folder=out)
    assert done.target == out / "a.tar.gz" and source.exists() and not done.trashed
    back = turn(backend, done.target, ZIP, folder=out)
    assert back.problems == []
    done = turn(backend, source, ZIP, trash_original=True)
    assert done.trashed and not done.kept and done.target.exists()
    assert not source.exists() and (tmp_path / "bin" / "a.rar").exists()


def test_original_kept_when_something_is_lost(
    backend: Backends, tree: Path, tmp_path: Path
) -> None:
    commented = make(backend, tmp_path / "c.rar", tree, comment=COMMENT)
    done = turn(backend, commented, SEVEN_ZIP, trash_original=True)
    assert done.comment_dropped and done.kept and commented.exists()
    secret = make(backend, tmp_path / "s.rar", tree, password=PASSWORD)
    done = turn(backend, secret, ZIP, PASSWORD, trash_original=True)
    assert done.unencrypted and done.kept and secret.exists()
    tagged = tree / ".hidden"
    os.setxattr(tagged, "user.xdg.tags", b"red")
    kept = make(backend, tmp_path / "m.rar", tree, keep_linux_metadata=True)
    done = turn(backend, kept, ZIP, trash_original=True)
    assert done.metadata_dropped and done.kept and kept.exists()
    assert not (tmp_path / "bin").exists()


def test_cancel_and_failure_leave_nothing(backend: Backends, tree: Path, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    source = make(backend, work / "a.rar", tree)
    control = JobControl()

    def stop(_: Progress) -> None:
        control.stop()

    with pytest.raises(ArchiveError) as caught:
        turn(backend, source, ZIP, control=control, progress=stop, trash_original=True)
    assert caught.value.kind is ErrorKind.CANCELLED
    assert [p.name for p in work.iterdir()] == ["a.rar"]
    source.write_bytes(source.read_bytes()[: source.stat().st_size // 2])
    with pytest.raises(ArchiveError):
        turn(backend, source, ZIP, trash_original=True)
    assert [p.name for p in work.iterdir()] == ["a.rar"]
