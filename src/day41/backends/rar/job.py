"""Run the engine for a long job and pass its progress on."""

from __future__ import annotations

import codecs
import os

from day41.backends.rar.progress import ProgressParser
from day41.backends.rar.sandbox import run
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import JobControl, ProgressCallback
from day41.process.runner import RunResult


def run_engine(
    argv: list[str],
    stdin: bytes | None,
    cwd: str | os.PathLike[str] | None,
    progress: ProgressCallback,
    control: JobControl,
) -> tuple[RunResult, int]:
    """The result and the number of items the engine reported as done."""
    parser = ProgressParser()
    decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def on_stdout(data: bytes) -> None:
        for update in parser.feed(decoder.decode(data)):
            progress(update)

    try:
        result = run(argv, stdin=stdin, cwd=cwd, control=control, on_stdout=on_stdout)
    except OSError as error:
        raise ArchiveError(ErrorKind.ENGINE_MISSING, str(error.strerror)) from error
    return result, len(parser.done)
