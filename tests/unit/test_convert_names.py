"""The name of a converted archive, and that nothing is ever overwritten."""

from itertools import islice
from pathlib import Path

import pytest

from day41.backends.shared.convert import _deliver
from day41.core.convert import ConvertOptions, names
from day41.core.formats import RAR, TAR_GZ, ZIP, Format


@pytest.mark.parametrize(
    ("source", "target", "wanted"),
    [
        ("a.rar", ZIP, ["a.zip", "a(1).zip", "a(2).zip"]),
        ("a.part1.rar", RAR, ["a.rar", "a(1).rar", "a(2).rar"]),
        ("v1.2.tar.xz", TAR_GZ, ["v1.2.tar.gz", "v1.2(1).tar.gz", "v1.2(2).tar.gz"]),
        (".zip", RAR, [".zip.rar", ".zip(1).rar", ".zip(2).rar"]),
    ],
)
def test_names(source: str, target: Format, wanted: list[str]) -> None:
    assert list(islice(names(Path(source), target), 3)) == wanted


def test_an_existing_file_is_never_overwritten(tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_text("mine")
    (tmp_path / "a(1).zip").symlink_to("nowhere")
    made = tmp_path / "made.zip"
    made.write_text("new")
    found = _deliver(made, tmp_path, tmp_path / "a.rar", ConvertOptions(ZIP))
    assert found == tmp_path / "a(2).zip" and found.read_text() == "new"
    assert (tmp_path / "a.zip").read_text() == "mine"
    assert (tmp_path / "a(1).zip").is_symlink()
