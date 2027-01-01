"""Help the user get RARLAB's rar: open the page, find the file, show the license, install."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from day41.backends.rar.install import PAGE, PATTERN, DoesNotRun, Package
from day41.ui.dialogs import _plain
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Background

LOOK_MS = 1500


class Installer(Protocol):
    @property
    def folder(self) -> Path: ...
    def supported(self) -> bool: ...
    def missing(self) -> bool: ...
    def find(self, folder: Path) -> Package | None: ...
    def read(self, path: Path) -> Package: ...
    def install(self, package: Package) -> None: ...


def downloads() -> Path:
    return Path(
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        or Path.home()
    )


class EngineDialog(QDialog):
    """Accepted when the engine is in place."""

    def __init__(
        self, installer: Installer, parent: QWidget | None = None, folder: Path | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Get RAR"))
        self._installer = installer
        self._downloads = folder or downloads()
        self._package: Package | None = None
        self._looking = False
        self._rejected = b""  # a package that did not run here
        self._background = Background(self)
        self._intro = self.tr(
            "Day 41 needs RARLAB's rar program, which is not part of Day 41.\n\n"
            "1. Open RARLAB's download page and download “RAR for Linux x64”.\n"
            "2. Come back here. Day 41 finds the file by itself if you save it in {folder}. "
            "If you save it somewhere else, choose it with “Choose file”."
        ).format(folder=escape_text(str(self._downloads)))
        self.text = _plain(self._intro)
        self.license = QPlainTextEdit()
        self.license.setReadOnly(True)
        self.license.hide()
        self.error = _plain("")
        self.error.setWordWrap(True)
        self.error.hide()
        self.page = QPushButton(self.tr("&Open download page"))
        self.choose = QPushButton(self.tr("&Choose file…"))
        self.install = QPushButton(self.tr("&Accept and install"))
        self.no = QPushButton(self.tr("Not now"))
        self.page.clicked.connect(lambda _=False: self._open_page())
        self.choose.clicked.connect(lambda _=False: self._choose())
        self.install.clicked.connect(lambda _=False: self._install())
        self.no.clicked.connect(self.reject)
        self.install.setAutoDefault(False)  # accepting takes a deliberate click
        self.install.hide()
        self.page.setDefault(True)
        row = QHBoxLayout()
        row.addStretch()
        for button in (self.page, self.choose, self.install, self.no):
            row.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(self.license, 1)
        layout.addWidget(self.error)
        layout.addLayout(row)
        self.setMinimumWidth(520)
        self._timer = QTimer(self)
        self._timer.setInterval(LOOK_MS)
        self._timer.timeout.connect(self._look)
        self._timer.start()
        self.finished.connect(lambda _: self._timer.stop())
        self._look()

    def reject(self) -> None:
        # Not while installing: Escape and the close button wait for the outcome.
        if self.no.isEnabled():
            super().reject()

    def _open_page(self) -> None:
        if not QDesktopServices.openUrl(QUrl(PAGE)):
            self.error.setText(
                self.tr("The web browser could not be opened. Go to {url} yourself.").format(
                    url=PAGE
                )
            )
            self.error.show()

    def _look(self) -> None:
        if self._looking:  # a slow disk
            return
        self._looking = True

        def looked(found: object) -> None:
            self._looking = False
            if (
                isinstance(found, Package)
                and found.data != self._rejected
                and self._package is None
                and self._timer.isActive()
            ):
                self._show(found)

        self._background.run(lambda: self._installer.find(self._downloads), looked)

    def _choose(self) -> None:
        dialog = QFileDialog(self, self.tr("Choose the downloaded file"), str(self._downloads))
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilters(
            [self.tr("RAR for Linux ({mask})").format(mask=PATTERN), self.tr("All files (*)")]
        )
        dialog.fileSelected.connect(lambda name: self.use(Path(name)))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def use(self, path: Path) -> None:
        def done(package: object) -> None:
            if isinstance(package, Package):
                self._show(package)
            else:
                self._fail(self.tr("This file is not a complete RAR for Linux package."))

        self._background.run(lambda: self._installer.read(path), done)

    def _show(self, package: Package) -> None:
        self._package = package
        self._timer.stop()
        text = self.tr(
            "Found {file}.\n\nThis is RARLAB's license for RAR. If you accept it, RAR is "
            "installed for you only, in {folder}."
        ).format(
            file=escape_text(str(package.path)), folder=escape_text(str(self._installer.folder))
        )
        if not package.known:
            text += "\n\n" + self.tr(
                "Day 41 does not know this version of the file. Go on only if you downloaded it "
                "from rarlab.com."
            )
        self.text.setText(text)
        self.license.setPlainText(package.license)
        self.license.show()
        self.error.hide()
        self.page.hide()
        self.install.show()
        self.no.setDefault(True)
        self.resize(660, 580)

    def _install(self) -> None:
        package = self._package
        if package is None:
            return
        buttons = (self.install, self.choose, self.no)
        for button in buttons:
            button.setEnabled(False)

        def done(error: object) -> None:
            for button in buttons:
                button.setEnabled(True)
            if isinstance(error, DoesNotRun):
                self._start_over(package)
                self._fail(
                    self.tr(
                        "This RAR does not run on this computer. Download “RAR for Linux x64” "
                        "from RARLAB's page and choose that file."
                    )
                )
            elif isinstance(error, Exception):
                self._fail(self.tr("RAR could not be installed."), error)
            else:
                self.accept()

        self._background.run(lambda: self._installer.install(package), done)

    def _start_over(self, package: Package) -> None:
        """Back to the first step, to look for another file than this one."""
        self._rejected = package.data
        self._package = None
        self.text.setText(self._intro)
        self.license.hide()
        self.install.hide()
        self.page.show()
        self.page.setDefault(True)
        self._timer.start()

    def _fail(self, text: str, error: object = "") -> None:
        detail = escape_text(str(error)[:300])
        self.error.setText(f"{text}\n{detail}" if detail else text)
        self.error.show()
