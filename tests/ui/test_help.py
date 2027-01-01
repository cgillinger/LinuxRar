import re
import tomllib
from importlib import resources
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import QDialog, QWidget

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.ui import help as help_topics
from day41.ui.language import SwedishTranslator
from day41.ui.main_window import MainWindow

ROOT = Path(__file__).parents[2]
# The installed package's copy: the proof of an RPM runs the tests against it.
HELP = Path(str(resources.files("day41").joinpath("resources/help")))
FILES = sorted(HELP.glob("*/*.md"))


def test_both_languages_have_exactly_the_listed_topics() -> None:
    for language in ("en", "sv"):
        found = sorted(p.stem for p in (HELP / language).glob("*.md"))
        assert found == sorted(help_topics.TOPICS)


@pytest.mark.parametrize("path", FILES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_topic_renders_and_its_links_lead_somewhere(qapp, path: Path) -> None:  # type: ignore[no-untyped-def]
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# ")
    document = QTextDocument()
    document.setMarkdown(text)
    assert help_topics.topic_title(text) in document.toPlainText()
    assert 150 <= len(re.findall(r"\w+(?:[-':\u2019]\w+)*", document.toPlainText())) <= 400
    for target in re.findall(r"\]\(([^)]+)\)", text):
        if not target.startswith("https://"):
            assert target.removesuffix(".md") in help_topics.TOPICS, target


def test_the_package_ships_the_topics() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "resources/help/*/*.md" in project["tool"]["setuptools"]["package-data"]["day41"]


def test_f1_opens_one_window_and_links_work(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.addAction(help_topics.action(parent))
    parent.show()
    parent.activateWindow()
    qtbot.waitUntil(parent.isActiveWindow)
    qtbot.keyClick(parent, Qt.Key.Key_F1)
    assert parent in help_topics._windows
    window = help_topics.show(parent)
    assert window.isVisible() and not window.isModal()
    assert not window.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose)
    assert window.language == "en" and window.topic == "getting-started"

    opened: list[str] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    window.browser.anchorClicked.emit(QUrl("shortcuts.md"))
    assert window.topic == "shortcuts" and "Ctrl+E" in window.browser.toPlainText()
    window.browser.anchorClicked.emit(QUrl("https://www.rarlab.com/"))
    assert opened == ["https://www.rarlab.com/"]
    window.close()
    assert help_topics.show(parent, "volumes") is window
    assert window.isVisible() and window.topic == "volumes"


def test_the_main_window_has_it_first_in_help(qtbot) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(LibarchiveBackend())
    qtbot.addWidget(window)
    menu = window.menuBar().actions()[-1].menu()
    first = menu.actions()[0]
    assert first.shortcut().toString() == "F1"
    first.trigger()
    shown = help_topics.show(window)
    assert shown.isVisible()

    # Usable while a window-modal dialog, like Add or Extract, is open.
    window.show()
    dialog = QDialog(window)
    dialog.open()
    row = shown.topics.visualItemRect(shown.topics.item(3)).center()
    at = shown.topics.viewport().mapTo(shown, row)
    qtbot.mouseClick(shown.windowHandle(), Qt.MouseButton.LeftButton, pos=at)
    assert shown.topic == help_topics.TOPICS[3]
    dialog.close()
    shown.close()


def test_swedish_pages_with_english_where_one_is_missing(qapp, qtbot) -> None:  # type: ignore[no-untyped-def]
    translator = SwedishTranslator()
    qapp.installTranslator(translator)
    try:
        parent = QWidget()
        qtbot.addWidget(parent)
        window = help_topics.show(parent)
        assert window.language == "sv"
        assert window.topics.item(0).text() == "Kom igång"
    finally:
        qapp.removeTranslator(translator)
    assert help_topics.topic_text("add", "xx") == help_topics.topic_text("add", "en")
