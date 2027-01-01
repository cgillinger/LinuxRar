"""Application entry point."""

from __future__ import annotations

import importlib
import sys

from PySide6.QtWidgets import QApplication

from day41.backends.router import Backends
from day41.ui.clipboard import release
from day41.ui.language import install_language
from day41.ui.main_window import MainWindow
from day41.ui.shell import ShellJob, parse_arguments
from day41.ui.theme import apply_theme


def main() -> int:
    # Before Qt sees them: it would take some file names for its own options.
    action, files = parse_arguments(sys.argv[1:])
    app = QApplication(sys.argv[:1])
    app.setApplicationName("day41")
    app.setApplicationDisplayName("Day 41")
    app.setDesktopFileName("io.github.cgillinger.day41")
    install_language(app)
    apply_theme()
    backend = Backends(
        importlib.import_module("day41.backends.rar.backend").RarBackend(),
        # Before libarchive, which would take the first volume of a ZIP for all of it.
        importlib.import_module("day41.backends.sevenzip.backend").SevenZipBackend(),
        importlib.import_module("day41.backends.libarchive.backend").LibarchiveBackend(),
    )
    license_service = importlib.import_module("day41.license.service").RarLicense()
    installer = importlib.import_module("day41.backends.rar.install").RarInstaller()
    window = MainWindow(backend, license_service=license_service, installer=installer)
    app.aboutToQuit.connect(lambda: window.jobs.stop_and_wait(3.0))
    app.aboutToQuit.connect(window.stop_finding)
    app.aboutToQuit.connect(window.temp.close)
    window.background.run(window.temp.sweep, lambda _: None)
    app.setWindowIcon(window.windowIcon())
    window.show()
    ShellJob(window, action, files).start()
    code = app.exec()
    release()
    return code


if __name__ == "__main__":
    sys.exit(main())
