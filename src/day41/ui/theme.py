"""The colours of the application: the system's, or a light or dark palette."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

from day41.core.settings import SettingsStore

Role = QPalette.ColorRole

# Window, base, alternate base, text, button, highlight, highlighted text,
# link, disabled text.
_LIGHT = (
    "#efefef",
    "#ffffff",
    "#f7f7f7",
    "#1a1a1a",
    "#efefef",
    "#2f6fd0",
    "#ffffff",
    "#1f5fbf",
    "#8c8c8c",
)
_DARK = (
    "#31363b",
    "#232629",
    "#2a2e32",
    "#eff0f1",
    "#3b4045",
    "#2f6fd0",
    "#ffffff",
    "#6cb0f0",
    "#7f8488",
)
# The platform's style and palette, as they were before the first change.
_original: tuple[int, str, QPalette] | None = None


def has_fusion() -> bool:
    return "fusion" in (name.lower() for name in QStyleFactory.keys())


def _palette(colors: tuple[str, ...]) -> QPalette:
    window, base, alternate, text, button, highlight, marked, link, dim = map(QColor, colors)
    palette = QPalette()
    for role, color in (
        (Role.Window, window),
        (Role.WindowText, text),
        (Role.Base, base),
        (Role.AlternateBase, alternate),
        (Role.ToolTipBase, base),
        (Role.ToolTipText, text),
        (Role.PlaceholderText, dim),
        (Role.Text, text),
        (Role.Button, button),
        (Role.ButtonText, text),
        (Role.BrightText, marked),
        (Role.Highlight, highlight),
        (Role.HighlightedText, marked),
        (Role.Link, link),
        (Role.LinkVisited, link),
        (Role.Light, button.lighter(130)),
        (Role.Midlight, button.lighter(115)),
        (Role.Mid, button.darker(130)),
        (Role.Dark, button.darker(160)),
        (Role.Shadow, button.darker(220)),
    ):
        palette.setColor(role, color)
    for role in (Role.WindowText, Role.Text, Role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, dim)
    return palette


def apply_theme(theme: str | None = None) -> None:
    """The stored theme unless one is given. Safe to call again."""
    global _original
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    if theme is None:
        theme = str(SettingsStore().load()["theme"])
    original = _original if _original is not None and _original[0] == id(app) else None
    if original is None:
        if theme == "system":
            return  # nothing has been changed
        _original = original = (id(app), app.style().objectName(), QPalette(app.palette()))
    _, style, palette = original
    # Light and dark use Fusion: native styles may ignore a palette.
    wanted = style if theme == "system" or not has_fusion() else "Fusion"
    app.setStyle(wanted)
    if theme == "light":
        app.setPalette(_palette(_LIGHT))
    elif theme == "dark":
        app.setPalette(_palette(_DARK))
    elif theme == "fusion":
        app.setPalette(app.style().standardPalette())
    else:
        app.setPalette(palette)
