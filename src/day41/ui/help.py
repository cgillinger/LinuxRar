"""Help → Help topics: our own Markdown pages, in English or Swedish."""

from __future__ import annotations

from importlib import resources
from importlib.resources.abc import Traversable
from weakref import WeakKeyDictionary

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSplitter,
    QTextBrowser,
    QWidget,
)

# The order of the list. Each is a file in resources/help/<language>/.
TOPICS = (
    "getting-started",
    "rar-engine",
    "shortcuts",
    "extract",
    "add",
    "passwords",
    "volumes",
    "formats",
    "name-encoding",
    "desktop",
    "find",
    "trouble",
)
_TITLE = "Day 41 help"
_windows: WeakKeyDictionary[QWidget, HelpWindow] = WeakKeyDictionary()


def help_folder() -> Traversable:
    return resources.files("day41").joinpath("resources/help")


def topic_text(topic: str, language: str) -> str:
    """The Markdown of a topic; English where ``language`` lacks it."""
    chosen = help_folder().joinpath(language, f"{topic}.md")
    if not chosen.is_file():
        chosen = help_folder().joinpath("en", f"{topic}.md")
    return chosen.read_text(encoding="utf-8")


def topic_title(text: str) -> str:
    return text.partition("\n")[0].lstrip("# ").strip()


class HelpWindow(QMainWindow):
    def __init__(self) -> None:
        # No parent: a dialog that is modal to the main window would block a child of it,
        # and the help should be readable beside the Add and Extract windows.
        super().__init__()
        # Closing the main window still ends the application.
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        title = self.tr("Day 41 help")
        self.setWindowTitle(title)
        # Follow the translator that is installed, not the setting: a changed
        # language only takes effect at the next start.
        self.language = "en" if title == _TITLE else "sv"
        self.topics = QListWidget()
        for topic in TOPICS:
            item = QListWidgetItem(topic_title(topic_text(topic, self.language)))
            item.setData(Qt.ItemDataRole.UserRole, topic)
            self.topics.addItem(item)
        self.browser = QTextBrowser()
        # Links are followed here, so that each topic keeps its own English fallback.
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._follow)
        self.topics.currentRowChanged.connect(self._load)
        splitter = QSplitter()
        splitter.addWidget(self.topics)
        splitter.addWidget(self.browser)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 560])
        self.setCentralWidget(splitter)
        close = QAction(self)
        close.setShortcut(QKeySequence("Esc"))
        close.triggered.connect(lambda _=False: self.close())
        self.addAction(close)
        self.resize(800, 580)
        self.topics.setCurrentRow(0)

    @property
    def topic(self) -> str:
        return TOPICS[self.topics.currentRow()]

    def show_topic(self, topic: str) -> None:
        self.topics.setCurrentRow(TOPICS.index(topic))

    def _load(self, row: int) -> None:
        if row >= 0:
            self.browser.setMarkdown(topic_text(TOPICS[row], self.language))

    def _follow(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
        elif (topic := url.path().removesuffix(".md")) in TOPICS:
            self.show_topic(topic)


def show(parent: QWidget, topic: str | None = None) -> HelpWindow:
    """The one help window of ``parent``, at ``topic`` if one is given."""
    window = _windows.get(parent)
    if window is None:
        window = _windows[parent] = HelpWindow()
    if topic is not None:
        window.show_topic(topic)
    window.showNormal()
    window.raise_()
    window.activateWindow()
    return window


def action(window: QWidget) -> QAction:
    made = QAction(window.tr("&Help topics"), window)
    made.setShortcut(QKeySequence("F1"))
    made.triggered.connect(lambda _=False: show(window))
    return made
