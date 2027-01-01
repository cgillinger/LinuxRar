"""Tools → Benchmark in the window, with a fake backend."""

import pytest
from PySide6.QtGui import QGuiApplication
from test_commands import Fake, License, done, load

from day41.core import benchmark
from day41.core.operations import Report
from day41.license.api import LicenseState
from day41.ui.benchmark import BenchmarkDialog
from day41.ui.main_window import MainWindow


class Measuring(Fake):
    def create(self, options, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("create", options))
        self._work(progress, control)
        options.archive.write_bytes(bytes(1024 * 1024))
        return Report()


@pytest.fixture
def backend():  # type: ignore[no-untyped-def]
    fake = Measuring()
    yield fake
    fake.go.set()


@pytest.fixture
def window(qtbot, backend, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(benchmark, "engine_version", lambda kind: "9.99")
    made = MainWindow(
        backend,
        license_service=License(LicenseState(False, day=1)),
        temp_root=tmp_path / "temp",
    )
    qtbot.addWidget(made)
    made.show()
    load(qtbot, made, tmp_path)
    yield made
    backend.go.set()
    made.jobs.cancel()
    made.wait_for_jobs(5)


def leftovers(window) -> list[str]:  # type: ignore[no-untyped-def]
    return [p.name for p in window.temp.root.glob("session-*/*") if p.is_dir()]


def start(window) -> BenchmarkDialog:  # type: ignore[no-untyped-def]
    assert window.benchmark_action.shortcut().toString() == "Alt+B"
    window.benchmark_action.trigger()
    dialog = window.findChild(BenchmarkDialog)
    dialog.run_button.click()
    return dialog


def test_the_dialog_shows_and_copies_the_figures(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    dialog = start(window)
    done(qtbot, window)
    text = dialog.text.toPlainText()
    assert dialog.isVisible()
    assert "not comparable with WinRAR" in text
    assert "Engine: RAR 9.99" in text
    assert f"Threads: {benchmark.thread_choices()[-1]}" in text
    assert "Resulting ratio: 3.1 %" in text
    assert "Data size: 32 MiB" in text
    options = backend.calls[0][1]
    assert options.level == 3
    assert options.threads == benchmark.thread_choices()[-1]
    assert dialog.run_button.text() == "&Run again"
    dialog.copy_button.click()
    assert QGuiApplication.clipboard().text() == text
    assert leftovers(window) == []


def test_cancel(qtbot, window, backend) -> None:  # type: ignore[no-untyped-def]
    backend.go.clear()
    dialog = start(window)
    qtbot.waitUntil(lambda: bool(backend.calls), timeout=5000)
    assert not dialog.isVisible()
    window.jobs.cancel()
    done(qtbot, window)
    assert dialog.isVisible()
    assert dialog.text.toPlainText() == ""
    assert not dialog.copy_button.isEnabled()
    assert leftovers(window) == []
