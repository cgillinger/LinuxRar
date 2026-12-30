"""The Swedish table matches the texts in the source, and Qt uses it."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QLocale

import day41
from day41.backends.rar.backend import RarBackend
from day41.core.profiles import builtin
from day41.ui import language
from day41.ui.main_window import MainWindow

SOURCE = Path(day41.__file__).parent
# Constants looked up through a table or a variable, not written inside tr().
TABLES = ("ui/messages.py",)


def calls(node: ast.AST) -> Iterator[ast.Call]:
    return (found for found in ast.walk(node) if isinstance(found, ast.Call))


def strings(node: ast.AST) -> set[str]:
    return {
        found.value
        for found in ast.walk(node)
        if isinstance(found, ast.Constant) and isinstance(found.value, str)
    }


def table_texts(path: Path) -> set[str]:
    """The sentences in messages.py: its dictionary values and known warnings."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Dict):
            for value in node.values:
                found |= strings(value)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == "known":
                assert isinstance(node.value, ast.Tuple)
                for pair in node.value.elts:
                    assert isinstance(pair, ast.Tuple)
                    found |= strings(pair.elts[1])
            elif node.targets[0].id == "other":
                found |= strings(node.value)
    return found


def source_texts() -> set[str]:
    found = {profile.name for profile in builtin()}
    for path in SOURCE.rglob("*.py"):
        for call in calls(ast.parse(path.read_text(encoding="utf-8"))):
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            if name in ("tr", "_tr", "translate") and call.args:
                argument = call.args[1 if name == "translate" and len(call.args) > 1 else 0]
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    found.add(argument.value)
    for table in TABLES:
        found |= table_texts(SOURCE / table)
    return found


def test_every_text_has_a_swedish_one_and_none_is_unused() -> None:
    texts, table = source_texts(), language.swedish_texts()
    assert sorted(texts - table.keys()) == []
    assert sorted(table.keys() - texts) == []


def test_placeholders_and_mnemonics_are_kept() -> None:
    for english, swedish in language.swedish_texts().items():
        assert swedish
        assert sorted(re.findall(r"\{\w*\}", english)) == sorted(re.findall(r"\{\w*\}", swedish))
        assert len(re.findall(r"&\w", english)) == len(re.findall(r"&\w", swedish)), english


@pytest.mark.parametrize(("system", "swedish"), [("sv-SE", True), ("en-US", False)])
def test_window_follows_the_system_language(  # type: ignore[no-untyped-def]
    qapp, qtbot, monkeypatch, system: str, swedish: bool
) -> None:
    class Locale:
        @staticmethod
        def system() -> "Locale":
            return Locale()

        def uiLanguages(self) -> list[str]:
            return [system]

    installed = []
    real_install = qapp.installTranslator

    def install(translator):  # type: ignore[no-untyped-def]
        installed.append(translator)
        return real_install(translator)

    monkeypatch.setattr(language, "QLocale", Locale)
    monkeypatch.setattr(qapp, "installTranslator", install)
    try:
        language.install_language(qapp)
        window = MainWindow(RarBackend())
        qtbot.addWidget(window)
        menus = [action.text() for action in window.menuBar().actions()]
        assert menus[0] == ("&Fil" if swedish else "&File")
        unknown = QCoreApplication.translate("anything", "No such text")
        assert unknown == "No such text"
    finally:
        for translator in installed:
            qapp.removeTranslator(translator)


def test_the_first_language_decides() -> None:
    assert language.wants_swedish(QLocale("sv_SE").uiLanguages())
    assert not language.wants_swedish(["en-GB", "sv-SE"])
