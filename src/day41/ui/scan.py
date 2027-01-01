"""Tools → Scan archive for viruses: the job and what it found."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit, QVBoxLayout, QWidget

from day41.core import scan
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import (
    ConflictCallback,
    JobControl,
    ProgressCallback,
    Report,
)
from day41.ui.dialogs import _plain
from day41.ui.entry_model import escape_text
from day41.ui.jobs import Outcome, Task
from day41.ui.messages import error_text

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow

_SHOWN = 1000  # infected files listed per archive


class ScanResultDialog(QDialog):
    """Only tells: nothing here deletes or opens anything."""

    def __init__(
        self, results: list[scan.Result], age: int | None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Virus scan"))
        layout = QVBoxLayout(self)
        if age is None:
            layout.addWidget(_plain(self.tr("The age of the virus signatures is not known.")))
        elif age > scan.OLD_DAYS:
            text = self.tr("Old signatures: the signatures are {days} days old.")
            layout.addWidget(_plain(text.format(days=age)))
        self.text = QPlainTextEdit("\n\n".join(self._describe(r, age) for r in results))
        self.text.setReadOnly(True)
        layout.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(640, 360)

    def _describe(self, result: scan.Result, age: int | None) -> str:
        verdict = {
            scan.Verdict.CLEAN: self.tr("clean"),
            scan.Verdict.INFECTED: self.tr("infected"),
            scan.Verdict.UNAVAILABLE: self.tr("not available"),
            scan.Verdict.LIMIT: self.tr("limit reached, not everything was scanned"),
            scan.Verdict.FAILED: self.tr("the scan failed"),
            scan.Verdict.ENCRYPTED: self.tr("not scanned: encrypted"),
        }[result.verdict]
        if age is not None and age > scan.OLD_DAYS:
            verdict += " (" + self.tr("signatures are {days} days old").format(days=age) + ")"
        lines = [f"{escape_text(result.archive.name)}: {verdict}"]
        if result.failure is scan.Failure.NOT_ARCHIVE:
            lines.append(self.tr("It is not an archive."))
        elif result.failure is scan.Failure.INCOMPLETE:
            lines.append(self.tr("Not everything in the archive could be unpacked."))
        elif result.failure is scan.Failure.TIMEOUT:
            lines.append(self.tr("The scanner did not finish in time."))
        elif result.failure is scan.Failure.NO_SIGNATURES:
            lines.append(
                self.tr(
                    "ClamAV has no virus signatures yet. Run once, as administrator: "
                    "systemctl enable --now clamav-freshclam. "
                    "It downloads them and keeps them current."
                )
            )
        if result.error is not None:
            lines.append(error_text(result.error))
        if result.detail:
            lines.append(escape_text(result.detail))
        if result.encrypted_names:
            lines.append(self.tr("The file names are encrypted and no password opens them."))
        elif result.encrypted:
            text = self.tr("Encrypted files that were not scanned: {count}")
            lines.append(text.format(count=result.encrypted))
        lines += [
            f"    {escape_text(path)}: {escape_text(name)}"
            for path, name in result.infected[:_SHOWN]
        ]
        if len(result.infected) > _SHOWN:
            text = self.tr("{count} more infected files are not listed.")
            lines.append(text.format(count=len(result.infected) - _SHOWN))
        return "\n".join(lines)


def scan_archives(window: MainWindow) -> None:
    title = window.tr("Virus scan")
    program = scan.find_scanner()
    if program is None:
        text = window.tr(
            "Scanning is not available: ClamAV is not installed. The package is called "
            "clamav in Fedora. Day 41 does not install it."
        )
        window._tell(title, text)
        return
    archives = window._archives()
    if not archives:
        window._tell(title, window.tr("Select one or more archives first."))
        return
    results: list[scan.Result] = []

    def task(archive: Path) -> Task:
        opened = window.session.is_open(archive)
        encoding = window.encoding_of(archive)
        backend, temp = window._backend, window.temp

        def run(
            password: str | None,
            progress: ProgressCallback,
            control: JobControl,
            on_conflict: ConflictCallback,
        ) -> Report:
            try:
                result = scan.scan_archive(
                    program,
                    backend,
                    archive,
                    password,
                    temp.new_folder,
                    progress,
                    control,
                    encoding,
                )
            except OSError as error:
                raise ArchiveError(ErrorKind.WRITE, error.strerror or "") from error
            results.append(result)
            # Said as a problem, so that "all jobs are done" does not sound clean.
            clean = result.verdict is scan.Verdict.CLEAN
            return Report(problems=[] if clean else [result.verdict.name])

        name = window.tr("Scanning {name} for viruses").format(name=archive.name)
        password = window._password if opened else None
        return Task(name, archive.name, run, password=password, target=archive)

    def done(outcome: Outcome) -> None:
        if outcome.cancelled:
            return
        window.result_dialog = ScanResultDialog(results, scan.signature_age(), window)
        window.result_dialog.open()

    window._start("scan", [task(a) for a in archives], done)
