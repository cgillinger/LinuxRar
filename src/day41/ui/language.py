"""Swedish texts: one table from the English source text, whatever the context."""

from __future__ import annotations

import json
from importlib import resources

from PySide6.QtCore import QLibraryInfo, QLocale, QObject, QTranslator
from PySide6.QtWidgets import QApplication

from day41.core.settings import SettingsStore


def swedish_texts() -> dict[str, str]:
    data = resources.files("day41").joinpath("resources/sv.json").read_text(encoding="utf-8")
    texts: dict[str, str] = json.loads(data)
    return texts


class SwedishTranslator(QTranslator):
    """Much code calls ``window.tr()`` from other classes, so contexts are ignored."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._texts = swedish_texts()

    def translate(
        self,
        context: str,
        source: str,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str | None:
        # None is Qt's null string: it asks the next translator, then uses the English.
        return self._texts.get(source)

    def isEmpty(self) -> bool:
        return not self._texts


def wants_swedish(languages: list[str]) -> bool:
    """The first language of the system decides."""
    return bool(languages) and languages[0].replace("_", "-").split("-")[0].lower() == "sv"


def install_language(app: QApplication) -> None:
    """Call before any window is created. The application owns the translators."""
    chosen = SettingsStore().load()["language"]
    if chosen == "en" or (chosen == "system" and not wants_swedish(QLocale.system().uiLanguages())):
        return
    qt = QTranslator(app)
    if qt.load("qtbase_sv", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt)
    # Installed last, so asked first.
    app.installTranslator(SwedishTranslator(app))
