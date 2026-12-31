"""The internal viewer: text or hex, never markup."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QPlainTextEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from day41.core.settings import SettingsStore
from day41.ui.dialogs import _plain
from day41.ui.entry_model import escape_text, format_size

VIEW_LIMIT = 1024 * 1024
HEX_LIMIT = 64 * 1024


@dataclass(frozen=True)
class Content:
    data: bytes
    size: int


def read_content(path: Path) -> Content:
    """Blocking. Only regular files: a pipe or device would never end."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        return Content(stream.read(VIEW_LIMIT), info.st_size)


def printable(text: str) -> str:
    """Lines and tabs stay; anything that could disguise text is made visible."""
    lines = text.replace("\r\n", "\n").split("\n")
    return "\n".join("\t".join(escape_text(p) for p in line.split("\t")) for line in lines)


def hex_dump(data: bytes) -> str:
    rows = []
    for start in range(0, len(data), 16):
        chunk = data[start : start + 16]
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        rows.append(f"{start:08x}  {chunk.hex(' '):<47}  {text}")
    return "\n".join(rows)


class ViewerDialog(QDialog):
    def __init__(self, name: str, content: Content, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.content = content
        self.setWindowTitle(self.tr("View {name}").format(name=escape_text(name)))
        self.as_text = QRadioButton(self.tr("&Text"))
        self.as_hex = QRadioButton(self.tr("&Hex"))
        self.note = _plain("")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        row = QHBoxLayout()
        row.addWidget(self.as_text)
        row.addWidget(self.as_hex)
        row.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.note)
        layout.addWidget(buttons)
        self.resize(760, 520)
        binary = b"\0" in content.data[:8192]
        start = SettingsStore().load()["viewer"]
        hexed = start == "hex" or (start == "auto" and binary)
        (self.as_hex if hexed else self.as_text).setChecked(True)
        self.as_hex.toggled.connect(lambda _: self._show())
        self._show()

    def _show(self) -> None:
        hexed = self.as_hex.isChecked()
        limit = HEX_LIMIT if hexed else VIEW_LIMIT
        data = self.content.data[:limit]
        self.text.setPlainText(
            hex_dump(data) if hexed else printable(data.decode("utf-8", "replace"))
        )
        note = self.tr("The viewer shows at most {limit}.").format(limit=format_size(limit))
        if self.content.size > len(data):
            note += " " + self.tr("This file is {size}; the rest is not shown.").format(
                size=format_size(self.content.size)
            )
        self.note.setText(note)
