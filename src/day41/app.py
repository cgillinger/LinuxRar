"""Application entry point."""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from day41.ui.clipboard import release
from day41.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("day41")
    app.setApplicationDisplayName("Day 41")
    app.setDesktopFileName("day41")
    parser = argparse.ArgumentParser(prog="day41")
    parser.add_argument("archive", nargs="?", type=Path, help="archive or folder to open")
    args = parser.parse_args(app.arguments()[1:])
    backend = importlib.import_module("day41.backends.rar.backend").RarBackend()
    license_service = importlib.import_module("day41.license.service").RarLicense()
    window = MainWindow(backend, license_service=license_service)
    app.aboutToQuit.connect(lambda: window.jobs.stop_and_wait(3.0))
    app.aboutToQuit.connect(window.temp.close)
    window.background.run(window.temp.sweep, lambda _: None)
    app.setWindowIcon(window.windowIcon())
    window.show()
    window.open_path(args.archive if args.archive is not None else Path.home())
    code = app.exec()
    release()
    return code


if __name__ == "__main__":
    sys.exit(main())
