from pathlib import Path

from day41.backends.shared.stage import deliver, staging
from day41.core.operations import ExtractOptions, JobControl, PathMode, Report


def run(tmp_path: Path, **kwargs: object) -> tuple[Report, list[str]]:
    options = ExtractOptions(tmp_path / "a.zip", tmp_path / "out", **kwargs)  # type: ignore[arg-type]
    outcome = Report()
    with staging(options) as (stage, destination):
        (stage / "sub.exe").mkdir()
        for name in ("sub.exe/Setup.EXE", "sub.exe/read.txt", "run.exe"):
            (stage / name).write_text("x")
        deliver(stage, destination, options, lambda _: None, outcome, JobControl())
    out = tmp_path / "out"
    return outcome, sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())


def test_matching_files_are_left_out(tmp_path: Path) -> None:
    outcome, files = run(tmp_path, skip_masks=["*.exe"])
    assert files == ["sub.exe/read.txt"]  # a folder is not a file, whatever its name
    assert (outcome.excluded, outcome.files_skipped, outcome.files_done) == (2, 2, 1)
    assert outcome.ok


def test_names_only_and_chosen_entries(tmp_path: Path) -> None:
    outcome, files = run(
        tmp_path, skip_masks=["SETUP.*"], path_mode=PathMode.NONE, entries=["sub.exe"]
    )
    assert files == ["read.txt"] and outcome.excluded == 1
