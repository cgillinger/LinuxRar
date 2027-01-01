"""Dialogs for repair, recovery records and recovery volumes."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListView,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from day41.core.operations import (
    ReconstructReport,
    RepairReport,
    RepairResult,
    VolumeRepairReport,
)
from day41.ui.dialogs import _ok_cancel, _PathEdit, _plain
from day41.ui.entry_model import escape_text, format_size

# Judged by name alone: a damaged file cannot be recognised by its content.
ARCHIVE_NAME = re.compile(r"\.(rar|r\d\d)$", re.IGNORECASE)
VOLUME_NAME = re.compile(r"(\.part\d+\.rar|\.r\d\d|\.rev)$", re.IGNORECASE)
_TECHNICAL_LIMIT = 500


class RepairDialog(QDialog):
    def __init__(self, archive: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.archive = archive
        self.setWindowTitle(self.tr("Repair {name}").format(name=escape_text(archive.name)))
        self.folder = _PathEdit()
        self.folder.set_path(str(archive.parent))
        browse = QPushButton(self.tr("&Browse…"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        layout = QVBoxLayout(self)
        layout.addWidget(_plain(self.tr("Folder for the repaired archive:")))
        layout.addLayout(row)
        layout.addWidget(
            _plain(self.tr("A new copy is written. The original file is not changed."))
        )
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(520)

    def _browse(self) -> None:
        dialog = QFileDialog(self, self.tr("Folder for the repaired archive"))
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setDirectory(self.folder.path())
        dialog.fileSelected.connect(self.folder.set_path)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def destination(self) -> Path:
        return self.archive.parent / os.path.expanduser(self.folder.path())

    def accept(self) -> None:
        if self.folder.path().strip():
            super().accept()


class ProtectDialog(QDialog):
    def __init__(self, archive: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Protect archive from damage"))
        self._size: int | None = None
        self.percent = QSpinBox()
        self.percent.setRange(1, 1000)  # the limit in RARLAB's manual
        self.percent.setValue(3)
        self.percent.setSuffix(" %")
        self.extra = _plain("")
        self.percent.valueChanged.connect(lambda _: self._estimate())
        layout = QVBoxLayout(self)
        layout.addWidget(
            _plain(
                self.tr("Add a recovery record to {name}, so that it can be repaired.").format(
                    name=escape_text(archive.name)
                )
            )
        )
        row = QHBoxLayout()
        row.addWidget(_plain(self.tr("Recovery record size:")))
        row.addWidget(self.percent)
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(self.extra)
        layout.addWidget(_ok_cancel(self))
        self.setMinimumWidth(420)

    def set_size(self, size: object) -> None:
        """The archive's size, or whatever went wrong when asking for it."""
        if isinstance(size, int):
            self._size = size
            self._estimate()

    def _estimate(self) -> None:
        if self._size is not None:
            extra = format_size(self._size * self.percent.value() // 100)
            self.extra.setText(self.tr("Extra size, approximately: {size}").format(size=extra))


class _ResultDialog(QDialog):
    def __init__(self, title: str, sentence: str, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.sentence = _plain(sentence)
        font = self.sentence.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.3)
        self.sentence.setFont(font)
        self.lists: list[QStringListModel] = []
        self.body = QVBoxLayout(self)
        self.body.addWidget(self.sentence)
        self.resize(560, 420)

    def add_list(self, title: str, items: Sequence[str]) -> None:
        if not items:
            return
        model = QStringListModel([escape_text(i) for i in items], self)
        view = QListView()
        view.setModel(model)
        view.setUniformItemSizes(True)  # thousands of rows are laid out at once otherwise
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.lists.append(model)
        self.body.addWidget(_plain(f"{title} ({len(items)})"))
        self.body.addWidget(view, 1)

    def finish(self, technical: list[str]) -> None:
        self.details_button = QPushButton(self.tr("Technical details"))
        self.details_button.setCheckable(True)
        self.details_button.setAutoDefault(False)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        shown = [escape_text(t) for t in technical[:_TECHNICAL_LIMIT]]
        self.details.setPlainText("\n".join(shown))
        self.details.hide()
        self.details_button.toggled.connect(self.details.setVisible)
        self.details_button.setVisible(bool(technical))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self.body.addStretch()
        row = QHBoxLayout()
        row.addWidget(self.details_button)
        row.addStretch()
        row.addWidget(buttons)
        self.body.addWidget(self.details)
        self.body.addLayout(row)


class RepairResultDialog(_ResultDialog):
    def __init__(
        self,
        report: RepairReport,
        show_folder: Callable[[Path], object],
        open_copy: Callable[[Path], object],
        parent: QWidget | None = None,
    ) -> None:
        saved = len(report.intact)
        total = saved + len(report.damaged) + len(report.lost)
        super().__init__("", "", parent)
        self.setWindowTitle(self.tr("Repair result"))
        complete = report.result is RepairResult.COMPLETE
        if complete:
            sentence = self.tr("Everything was saved")
        elif report.result is RepairResult.NOTHING:
            sentence = self.tr("Nothing could be saved")
        elif total > saved:
            sentence = self.tr("{saved} of {total} files were saved").format(
                saved=saved, total=total
            )
        else:  # something is missing, but not which
            sentence = self.tr("Some files were saved, but others may be missing")
        self.sentence.setText(sentence)
        self.add_list(self.tr("Damaged files"), report.damaged)
        self.add_list(self.tr("Lost files"), report.lost)
        self.path: QLabel | None = None
        output = report.output
        if output is not None and report.result is not RepairResult.NOTHING:
            title = self.tr("The repaired copy:") if complete else self.tr("The new copy:")
            self.body.addWidget(_plain(title))
            self.path = _plain(escape_text(str(output)))
            self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.body.addWidget(self.path)
            self.show_button = QPushButton(self.tr("Show in &folder"))
            self.open_button = QPushButton(self.tr("&Open"))
            self.show_button.clicked.connect(lambda _=False: show_folder(output.parent))

            def open_it() -> None:
                self.accept()
                open_copy(output)

            self.open_button.clicked.connect(lambda _=False: open_it())
            row = QHBoxLayout()
            for button in (self.show_button, self.open_button):
                button.setAutoDefault(False)
                row.addWidget(button)
            row.addStretch()
            self.body.addLayout(row)
        record = self.tr("Recovery record: {answer}").format(
            answer=self.tr("yes") if report.had_recovery_record else self.tr("no")
        )
        blocks = self.tr("Blocks recovered: {count}").format(count=report.blocks_recovered)
        self.finish([record, blocks, *report.problems])


class VolumeRepairResultDialog(_ResultDialog):
    def __init__(
        self,
        report: VolumeRepairReport,
        show_folder: Callable[[Path], object],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("", "", parent)
        self.setWindowTitle(self.tr("Repair result"))
        if report.failed:
            sentence = self.tr("{failed} of {total} volumes could not be repaired").format(
                failed=len(report.failed), total=report.total
            )
        elif not report.complete:
            sentence = self.tr("The volume set is still incomplete or damaged")
        elif report.repaired:
            sentence = self.tr("The volume set can be repaired")
        else:
            sentence = self.tr("No damage was found in the volume set")
        self.sentence.setText(sentence)
        self.sentence.setWordWrap(True)
        if report.missing:
            text = self.tr("{name} is missing.").format(name=escape_text(report.missing))
            self.body.addWidget(_plain(text))
        self.add_list(self.tr("Volumes repaired"), report.repaired)
        self.add_list(self.tr("Volumes that could not be repaired"), report.failed)
        self.add_list(self.tr("Volumes without a recovery record"), report.unprotected)
        if report.outputs:
            if report.complete:
                self.body.addWidget(
                    _plain(self.tr("With the new copies the whole set tests fine."))
                )
            folder = report.outputs[0].parent
            text = self.tr(
                "The new copies, named fixed.…, are in {folder}. The originals are not "
                "changed. To use a copy, put it in place of the damaged volume, under "
                "that volume's name."
            ).format(folder=escape_text(str(folder)))
            note = _plain(text)
            note.setWordWrap(True)
            self.body.addWidget(note)
            self.show_button = QPushButton(self.tr("Show in &folder"))
            self.show_button.setAutoDefault(False)
            self.show_button.clicked.connect(lambda _=False: show_folder(folder))
            row = QHBoxLayout()
            row.addWidget(self.show_button)
            row.addStretch()
            self.body.addLayout(row)
        self.finish(report.problems)


class ReconstructResultDialog(_ResultDialog):
    def __init__(self, report: ReconstructReport, parent: QWidget | None = None) -> None:
        super().__init__("", "", parent)
        self.setWindowTitle(self.tr("Reconstruction result"))
        self.sentence.setText(
            self.tr("The volume set is complete")
            if report.complete
            else self.tr("The volume set is still incomplete or damaged")
        )
        self.add_list(self.tr("Volumes restored"), [str(p) for p in report.restored])
        self.add_list(
            self.tr("Damaged originals, set aside as .bad"), [str(p) for p in report.set_aside]
        )
        if not report.restored:
            self.body.addWidget(_plain(self.tr("No volumes were restored.")))
        self.finish(report.problems)
