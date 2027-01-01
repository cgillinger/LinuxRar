"""The password held in memory for the archive that is open now, and its key.

It is never written anywhere. A job gets it only if it works on that archive.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QIcon, QMouseEvent
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel

from day41.ui.entry_model import escape_text

if TYPE_CHECKING:
    from day41.ui.main_window import MainWindow, PasswordDialog
    from day41.ui.queue import Pending

# In these a password encrypts what is added: only what was chosen for them is used.
_WRITING = ("create", "update")


class KeyLabel(QLabel):
    clicked = Signal()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class SessionPassword(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.w = window
        self.value: str | None = None
        self.dialog: PasswordDialog | None = None
        self.key = KeyLabel()
        pixmap = QIcon.fromTheme("dialog-password").pixmap(16, 16)
        if pixmap.isNull():
            self.key.setText("\U0001f511")
        else:
            self.key.setPixmap(pixmap)
        self.key.setToolTip(self.tr("A session password is set for this archive"))
        self.key.setAccessibleName(self.key.toolTip())
        self.key.setCursor(Qt.CursorShape.PointingHandCursor)
        self.key.clicked.connect(self.ask)
        self.key.hide()

    def set(self, password: str | None) -> None:
        self.value = password or None
        self.key.setVisible(self.value is not None)

    def is_open(self, target: Path | None) -> bool:
        return self.w.in_archive and target == Path(self.w.archive)

    def fill(self, job: Pending) -> None:
        """When a job starts: it may have been queued before the password was known."""
        if job.kind in _WRITING:
            return
        for task in job.tasks:
            if task.password is None and self.is_open(task.target):
                task.password = self.value

    def clear(self) -> None:
        self.set(None)
        if self.w.find_dialog is not None:
            self.w.find_dialog.forget_password()

    def ask(self) -> None:
        from day41.ui.main_window import PasswordDialog  # it imports this module

        w = self.w
        if not w.in_archive or self.dialog is not None:
            return
        archive = w.archive
        dialog = PasswordDialog(os.path.basename(archive), False, w)
        self.dialog = dialog
        dialog.setWindowTitle(self.tr("Session password"))
        # Never filled in: "Show" would reveal it.
        text = (
            self.tr("A session password is set for {name}. Enter another one to replace it:")
            if self.value is not None
            else self.tr("Enter the password for {name}:")
        )
        label = cast(QLabel, dialog.findChild(QLabel))  # PasswordDialog has both
        buttons = cast(QDialogButtonBox, dialog.findChild(QDialogButtonBox))
        label.setText(text.format(name=escape_text(os.path.basename(archive))))
        clear = buttons.addButton(self.tr("&Clear"), QDialogButtonBox.ButtonRole.ResetRole)
        clear.setAutoDefault(False)
        clear.setEnabled(self.value is not None)

        def cleared() -> None:
            self.clear()
            dialog.reject()

        clear.clicked.connect(lambda _=False: cleared())

        def finished(result: int) -> None:
            password = dialog.take_password()
            self.dialog = None
            dialog.deleteLater()
            if result != QDialog.DialogCode.Accepted or not password or w.archive != archive:
                return
            changed = password != self.value
            self.set(password)
            if changed and w.listing is not None and w.listing.headers_encrypted:
                w._relist()

        dialog.finished.connect(finished)
        dialog.open()
