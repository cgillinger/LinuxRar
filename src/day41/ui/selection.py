"""Select, deselect and invert rows of the list, as with WinRAR's numpad keys.

A mask is matched against the name shown, without folders and without the "*"
that marks an encrypted file. Case never matters, only * and ? are special,
and "*.*" means everything, as in Windows and in Find.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from fnmatch import translate

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QObject
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from day41.ui.entry_model import EntryModel, escape_text

_Flag = QItemSelectionModel.SelectionFlag


def mask_filter(mask: str) -> Callable[[str], bool]:
    mask = mask.casefold()
    if mask == "*.*":
        mask = "*"
    match = re.compile(translate(mask.replace("[", "[[]"))).match
    return lambda name: match(name.casefold()) is not None


class MaskDialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        label = QLabel(self.tr("File mask:"))
        self.mask_edit = QLineEdit("*.*")
        self.mask_edit.selectAll()
        label.setBuddy(self.mask_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self.mask_edit)
        layout.addWidget(buttons)


class Selector(QObject):
    """Works on the rows the list holds now; the ".." row is never touched."""

    def __init__(
        self,
        view: QTableView,
        model: EntryModel,
        window: QWidget,
        focus: Callable[[], None],
    ) -> None:
        super().__init__(window)
        self._view = view
        self._model = model
        self._window = window
        self._focus = focus
        self.dialog: MaskDialog | None = None

    def select_group(self) -> None:
        self._ask(self.tr("Select group"), _Flag.Select)

    def deselect_group(self) -> None:
        self._ask(self.tr("Deselect group"), _Flag.Deselect)

    def invert(self) -> None:
        self._apply(lambda _: True, _Flag.Toggle)

    def _ask(self, title: str, how: QItemSelectionModel.SelectionFlag) -> None:
        if self.dialog is not None:
            return
        dialog = MaskDialog(title, self._window)
        self.dialog = dialog

        def finished(result: int) -> None:
            self.dialog = None
            dialog.deleteLater()
            if result == QDialog.DialogCode.Accepted:
                matches = mask_filter(dialog.mask_edit.text())
                self._apply(matches, how)
            self._focus()

        dialog.finished.connect(finished)
        dialog.open()

    def _apply(
        self, matches: Callable[[str], bool], how: QItemSelectionModel.SelectionFlag
    ) -> None:
        model = self._model
        rows = [
            row
            for row, node in enumerate(model.rows, model.offset)
            if matches(escape_text(node.name))
        ]
        chosen = QItemSelection()
        first = 0
        # One range for each run of rows: a range for each row is slow.
        for at, row in enumerate(rows):
            if at + 1 == len(rows) or rows[at + 1] != row + 1:
                chosen.select(model.index(rows[first], 0), model.index(row, 0))
                first = at + 1
        self._view.selectionModel().select(chosen, how | _Flag.Rows)
