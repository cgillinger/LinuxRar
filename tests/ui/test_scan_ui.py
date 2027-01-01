import os
from pathlib import Path

import pytest
from test_window import Fake, backend, folder, load, opened, window  # noqa: F401

from day41.core import scan
from day41.core.operations import ExtractOptions, Report


@pytest.fixture
def scanner(tmp_path_factory, monkeypatch, backend):  # type: ignore[no-untyped-def]  # noqa: F811
    """A fake clamscan whose body the test chooses, and a backend that can unpack."""
    place = tmp_path_factory.mktemp("bin")
    program = place / "clamscan"
    monkeypatch.setattr(scan, "find_scanner", lambda: str(program))
    monkeypatch.setattr(scan, "signature_age", lambda: 0)

    def extract(options: ExtractOptions, *_: object) -> Report:
        for entry in backend.list_archive(options.archive).entries:
            if options.entries is None or entry.path in options.entries:
                path = options.destination / entry.path.strip("/").replace("../", "")
                if entry.is_dir:
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"x")
        return Report()

    backend.extract = extract

    def script(body: str) -> None:
        program.write_text(f"#!/bin/sh\nfor last; do :; done\n{body}\n")
        os.chmod(program, 0o755)

    script("exit 0")
    return script


def shown(qtbot, window) -> str:  # type: ignore[no-untyped-def]  # noqa: F811
    window.result_dialog = None
    window.scan_action.trigger()
    qtbot.waitUntil(lambda: window.result_dialog is not None, timeout=5000)
    return window.result_dialog.text.toPlainText()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("exit 0", "a.rar: "),
        ('echo "$last/etc: Bad\x1bName FOUND"; exit 1', "    etc: Bad\\u001bName"),
        ("echo broken >&2; exit 2", "the scan failed\nbroken"),
    ],
)
def test_the_dialog_tells_the_state(qtbot, window, scanner, body: str, expected: str) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    scanner(body)
    load(qtbot, window, "a.rar")
    assert expected in shown(qtbot, window)


def test_old_signatures_stand_beside_the_verdict(qtbot, window, scanner, monkeypatch) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    monkeypatch.setattr(scan, "signature_age", lambda: 15)
    load(qtbot, window, "a.rar")
    assert "(signatures are 15 days old)" in shown(qtbot, window)


def test_not_an_archive_on_disk(qtbot, window, scanner) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    window.view.setCurrentIndex(window.model.index(window.model.row_of("notes.txt"), 0))
    window.view.selectRow(window.model.row_of("notes.txt"))
    assert "It is not an archive." in shown(qtbot, window)


def test_without_clamscan(qtbot, window, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    monkeypatch.setenv("PATH", str(tmp_path))
    window.scan_action.trigger()
    assert "clamav" in window.message.text() and "not installed" in window.message.text()
    assert not window.jobs.busy
