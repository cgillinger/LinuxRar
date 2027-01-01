import os
import threading
from pathlib import Path

import pytest

from day41.core import diskinfo


def count(*paths: Path, **options: object) -> diskinfo.Totals:
    return diskinfo.walk(
        [str(p) for p in paths],
        diskinfo.Totals(),
        threading.Event(),
        **options,  # type: ignore[arg-type]
    )


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"a" * 10)
    (root / "sub" / "b.TXT").write_bytes(b"b" * 20)
    (root / "sub" / "c.bin").write_bytes(b"c" * 300)
    (root / "plain").write_bytes(b"")
    os.utime(root / "a.txt", ns=(4_000_000_000 * 10**9, 4_000_000_000 * 10**9))
    return root


def test_counts(tree: Path) -> None:
    totals = count(tree)
    assert (totals.files, totals.folders, totals.links, totals.size) == (4, 2, 0, 330)
    assert totals.largest == (300, str(tree / "sub" / "c.bin"))
    assert totals.newest_ns == 4_000_000_000 * 10**9
    assert totals.top_types() == [(".bin", 1, 300), (".txt", 2, 30), ("", 1, 0)]
    assert totals.on_disk == sum(os.lstat(p).st_blocks * 512 for p in [tree, *tree.rglob("*")])
    assert not totals.limited and not totals.cancelled
    inside = count(tree, contents=True)
    assert (inside.files, inside.folders) == (4, 1)


def test_symlinks_are_not_followed(tree: Path, tmp_path: Path) -> None:
    (tmp_path / "links").mkdir()
    (tmp_path / "links" / "folder").symlink_to(tree)
    (tmp_path / "links" / "file").symlink_to(tree / "a.txt")
    totals = count(tmp_path / "links")
    assert (totals.files, totals.folders, totals.links, totals.size) == (0, 1, 2, 0)
    chosen = count(tmp_path / "links" / "folder")
    assert (chosen.files, chosen.folders, chosen.links) == (0, 0, 1)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")
def test_unreadable_folder_is_counted(tree: Path) -> None:
    (tree / "sub").chmod(0)
    try:
        totals = count(tree)
    finally:
        (tree / "sub").chmod(0o755)
    assert (totals.unreadable, totals.files, totals.folders) == (1, 2, 2)


def test_limit(tree: Path) -> None:
    totals = count(tree, limit=3)
    assert totals.limited and totals.entries == 3
    assert not count(tree, limit=6).limited


def test_estimate_compressible_and_random(tmp_path: Path) -> None:
    (tmp_path / "zeros").write_bytes(bytes(100_000))
    (tmp_path / "noise").write_bytes(os.urandom(100_000))
    ratios = {}
    for name in ("zeros", "noise"):
        result = diskinfo.estimate([(100_000, str(tmp_path / name))], threading.Event())
        assert result.sampled == 100_000
        ratios[name] = result.ratio
    assert ratios["zeros"] < 0.05  # type: ignore[operator]
    assert ratios["noise"] > 0.99  # type: ignore[operator]


def test_estimate_spreads_the_sample(tmp_path: Path) -> None:
    (tmp_path / "big").write_bytes(b"x" * 50)
    (tmp_path / "small").write_bytes(b"y" * 15)
    files = [(15, str(tmp_path / "small")), (50, str(tmp_path / "big"))]
    read: list[int] = []
    result = diskinfo.estimate(files, threading.Event(), read.append, sample=35, chunk=10)
    # 10 of each file, then 10 more of the big one and what is left of the sample.
    assert read == [10, 20, 30, 35]
    assert result.sampled == 35
    assert diskinfo.estimate(files, threading.Event(), chunk=10).sampled == 65


def test_estimate_opens_only_regular_files(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "link").symlink_to("/etc/hostname")
    files = [(5, str(tmp_path / "pipe")), (5, str(tmp_path / "link")), (5, str(tmp_path / "no"))]
    result = diskinfo.estimate(files, threading.Event())
    assert result.sampled == 0 and result.ratio is None
