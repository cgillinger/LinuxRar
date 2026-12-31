import errno
import os
import threading
import time
from pathlib import Path

import pytest

from day41.backends.shared import files
from day41.backends.shared.swap import private_copy
from day41.core.operations import JobControl, Progress


@pytest.fixture
def like_rclone(monkeypatch: pytest.MonkeyPatch) -> None:
    class Library:
        renameat2 = None

    def refuse(*args: object, **options: object) -> None:
        raise OSError(errno.EPERM, "no hard links")

    monkeypatch.setattr(files.ctypes, "CDLL", lambda *args, **options: Library())
    monkeypatch.setattr(os, "link", refuse)


def test_rename_without_flag_or_links(like_rclone: None, tmp_path: Path) -> None:
    (tmp_path / "a").write_text("new")
    files.rename_new(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").read_text() == "new" and os.listdir(tmp_path) == ["b"]


def test_it_never_replaces(like_rclone: None, tmp_path: Path) -> None:
    (tmp_path / "a").write_text("new")
    (tmp_path / "b").write_text("mine")
    with pytest.raises(FileExistsError):
        files.rename_new(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").read_text() == "mine" and (tmp_path / "a").read_text() == "new"


def test_a_failed_swap_leaves_no_empty_file(like_rclone: None, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        files.rename_new(tmp_path / "missing", tmp_path / "b")
    assert os.listdir(tmp_path) == []


def test_copy_reports_and_can_be_paused(tmp_path: Path) -> None:
    archive = tmp_path / "a.rar"
    archive.write_bytes(os.urandom(5 << 20))
    seen: list[Progress] = []
    control = JobControl()

    def progress(value: Progress) -> None:
        seen.append(value)
        if len(seen) == 2:
            control.pause()

    def copy() -> None:
        with private_copy(archive, control, lambda _: 1 << 40, progress) as work:
            assert work.path.read_bytes() == archive.read_bytes()

    thread = threading.Thread(target=copy)
    thread.start()
    time.sleep(0.3)
    assert len(seen) == 2 and thread.is_alive()
    control.resume()
    thread.join(5)
    assert [p.total_percent for p in seen] == [20, 40, 60, 80, 100, None]
    assert all(p.copying for p in seen[:-1]) and seen[-1].unknown


def test_change_on_a_file_system_without_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(path: object) -> list[str]:
        raise OSError(errno.EOPNOTSUPP, "no tags")

    monkeypatch.setattr(os, "listxattr", refuse)
    archive = tmp_path / "a.rar"
    archive.write_text("old")
    control = JobControl()
    with private_copy(archive, control, lambda _: 1 << 40, lambda _: None) as work:
        work.path.write_text("new")
        work.commit(control)
    assert archive.read_text() == "new"
