"""Each setting, what it changes and what it leaves alone."""

from pathlib import Path

import pytest
from PySide6.QtGui import QAction, QPalette
from PySide6.QtWidgets import QApplication
from test_commands import Fake

from day41.backends.base import Capability
from day41.core import errorlog, integration
from day41.core.formats import CREATABLE, Format
from day41.core.models import ArchiveError, ErrorKind
from day41.core.operations import Report
from day41.core.places import PlacesStore
from day41.core.profiles import ProfileStore
from day41.core.settings import SettingsStore
from day41.ui import language
from day41.ui.entry_model import SIZE
from day41.ui.main_window import MainWindow
from day41.ui.settings import SettingsDialog
from day41.ui.shell import Action, ShellJob
from day41.ui.theme import apply_theme
from day41.ui.viewer import Content, ViewerDialog


class Many(Fake):
    creatable: tuple[Format, ...] = CREATABLE

    def __init__(self) -> None:
        super().__init__()
        self.capabilities = Fake.capabilities | Capability.EDIT | Capability.COMMENT


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "report.txt").write_bytes(b"x" * 12345)
    (tmp_path / "work" / ".secret").write_text("x")
    (tmp_path / "fixed").mkdir()
    (tmp_path / "a.rar").write_bytes(b"x")
    return tmp_path


def start(qtbot, folder: Path) -> MainWindow:  # type: ignore[no-untyped-def]
    window = MainWindow(Many())
    qtbot.addWidget(window)
    window.show()
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(folder / "work")
    return window


def settings(window: MainWindow) -> SettingsDialog:
    window.settings_action.trigger()
    assert window.settings_dialog is not None
    return window.settings_dialog


def add(qtbot, window: MainWindow) -> tuple[str, int]:  # type: ignore[no-untyped-def]
    window.view.selectRow(window.model.row_of("report.txt"))
    window.add_files()
    qtbot.waitUntil(lambda: window.add_dialog is not None)
    dialog = window.add_dialog
    assert dialog is not None
    found = str(dialog.archive_path()), dialog.level.currentData()
    dialog.reject()
    return found


def extract(qtbot, window: MainWindow, archive: Path) -> str:  # type: ignore[no-untyped-def]
    window.flows.extract_to([archive])
    qtbot.waitUntil(lambda: window.extract_dialog is not None)
    dialog = window.extract_dialog
    assert dialog is not None
    found = dialog.destination.path()
    dialog.reject()
    return found


def test_ok_saves_only_what_changed(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    dialog = settings(window)
    SettingsStore().save({"level": 5})  # another Day 41, while the window is open
    dialog.viewer.setCurrentIndex(dialog.viewer.findData("hex"))
    dialog.accept()
    values = SettingsStore().load()
    assert values["level"] == 5 and values["viewer"] == "hex"


def test_format_and_method_for_new_archives(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    work = folder / "work"
    assert add(qtbot, window) == (str(work / "report.rar"), 3)
    dialog = settings(window)
    dialog.format.setCurrentIndex(dialog.format.findData("ZIP"))
    dialog.level.setCurrentIndex(5)
    dialog.accept()
    assert add(qtbot, window) == (str(work / "report.zip"), 5)
    # A default profile decides instead.
    dialog = settings(window)
    dialog.profile.setCurrentIndex(dialog.profile.findData("Files backup"))
    assert not dialog.format.isEnabled() and not dialog.level.isEnabled()
    assert not dialog.why.isHidden()
    dialog.accept()
    assert ProfileStore().default == "Files backup"
    name, level = add(qtbot, window)  # the profile's own mask adds a date
    assert name.startswith(str(work / "report")) and name.endswith(".rar") and level == 3


def test_the_menu_entry_with_a_name_keeps_its_promise(qtbot, folder, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"format": "ZIP", "add_folder": str(folder / "fixed")})
    window = start(qtbot, folder)
    made: list[Path] = []
    monkeypatch.setattr(
        window.flows, "_create", lambda jobs, **_: made.extend(j.archive for j in jobs)
    )
    source = folder / "work" / "report.txt"
    ShellJob(window, Action.ADD_TO_NAME, [source])._add(Action.ADD_TO_NAME, [(source, False)])
    qtbot.waitUntil(lambda: bool(made))
    assert made == [folder / "work" / "report.rar"]


def test_fixed_folders(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    fixed = folder / "fixed"
    window = start(qtbot, folder)
    dialog = settings(window)
    for choice in (dialog.add_folder, dialog.extract_folder):
        choice.fixed.setChecked(True)
        choice.path.setText("relative")
    dialog.accept()
    assert dialog.error.text() and window.settings_dialog is dialog
    for choice in (dialog.add_folder, dialog.extract_folder):
        choice.path.setText(str(fixed))
    dialog.accept()
    assert add(qtbot, window)[0] == str(fixed / "report.rar")
    assert extract(qtbot, window, folder / "a.rar") == str(fixed / "a")
    direct: list[Path] = []
    window.flows._extract = lambda jobs, **_: direct.extend(j.destination for j in jobs)  # type: ignore[method-assign]
    window.flows.extract_now([folder / "a.rar"])
    window.flows.extract_now([folder / "a.rar"], here=True)
    assert direct == [folder / "a", folder]
    fixed.rmdir()
    assert add(qtbot, window)[0] == str(folder / "work" / "report.rar")
    assert extract(qtbot, window, folder / "a.rar") == str(folder / "a")


def test_hidden_files_and_bytes(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    size = lambda w: w.model.index(w.model.row_of("report.txt"), SIZE).data()  # noqa: E731
    short = size(window)
    dialog = settings(window)
    dialog.show_hidden.setChecked(True)
    dialog.exact_sizes.setChecked(True)
    dialog.accept()
    assert window.hidden_action.isChecked() and window.model.row_of(".secret") >= 0
    assert "".join(c for c in size(window) if c.isdigit()) == "12345" and size(window) != short
    again = start(qtbot, folder)
    assert again.hidden_action.isChecked() and size(again) == size(window)
    again.hidden_action.trigger()
    assert SettingsStore().load()["show_hidden"] is False
    again.hidden_action.setChecked(True)  # not the user's choice: not stored
    assert SettingsStore().load()["show_hidden"] is False


def test_large_exact_sizes(qtbot) -> None:  # type: ignore[no-untyped-def]
    from day41.ui.entry_model import format_bytes

    assert "".join(c for c in format_bytes(5 * 1024**3) if c.isdigit()) == "5368709120"


@pytest.mark.parametrize(
    ("chosen", "data", "hexed"),
    [("auto", b"a", False), ("auto", b"\0", True), ("text", b"\0", False), ("hex", b"a", True)],
)
def test_viewer_start(qtbot, chosen: str, data: bytes, hexed: bool) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"viewer": chosen})
    dialog = ViewerDialog("f", Content(data, len(data)))
    qtbot.addWidget(dialog)
    assert dialog.as_hex.isChecked() is hexed


@pytest.mark.parametrize(
    ("chosen", "system", "swedish"),
    [("sv", "en-US", True), ("en", "sv-SE", False), ("system", "sv-SE", True)],
)
def test_language(qapp, monkeypatch, chosen: str, system: str, swedish: bool) -> None:  # type: ignore[no-untyped-def]
    class Locale:
        @staticmethod
        def system() -> "Locale":
            return Locale()

        def uiLanguages(self) -> list[str]:
            return [system]

    installed: list[object] = []
    monkeypatch.setattr(language, "QLocale", Locale)
    monkeypatch.setattr(qapp, "installTranslator", installed.append)
    SettingsStore().save({"language": chosen})
    language.install_language(qapp)
    assert any(isinstance(t, language.SwedishTranslator) for t in installed) is swedish


def test_unsaved_settings_are_told(qtbot, folder, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)

    def fail(self, changes):  # type: ignore[no-untyped-def]
        raise OSError("full")

    monkeypatch.setattr(SettingsStore, "save", fail)
    dialog = settings(window)
    dialog.exact_sizes.setChecked(True)
    dialog.accept()
    assert window.message is not None and window.message.isVisible()


def test_shortcuts_are_unique(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    used = [key.toString() for action in window.findChildren(QAction) for key in action.shortcuts()]
    assert "Ctrl+S" in used and len(used) == len(set(used))
    options = window.menuBar().actions()[4].menu()
    assert options.actions()[-1] is window.settings_action  # type: ignore[union-attr]


def test_an_existing_archive_is_left_alone(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"format": "ZIP", "level": 5, "add_folder": str(folder / "fixed")})
    window = start(qtbot, folder)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(folder / "a.rar")
    window.flows.add_to_open_archive([str(folder / "work" / "report.txt")])
    dialog = window.add_dialog
    assert dialog is not None
    assert dialog.archive_path() == folder / "a.rar" and dialog.level.currentData() == 3
    dialog.reject()


def test_a_format_that_cannot_be_created_is_ignored_and_kept(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"format": "ZIP"})
    window = MainWindow(Fake())
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(folder / "work")
    assert add(qtbot, window)[0] == str(folder / "work" / "report.rar")
    settings(window).accept()
    assert SettingsStore().load()["format"] == "ZIP"


def test_security_and_integration_tabs(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    dialog = settings(start(qtbot, folder))
    titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
    assert titles[-3:] == ["Security", "Integration", "Toolbar"]
    qtbot.waitUntil(lambda: not dialog.opens_note.isHidden())  # no xdg-mime here
    assert not any(box.isEnabled() for box in dialog.opens.values())
    dialog.skip_masks.setPlainText("a/b")
    dialog.accept()
    assert SettingsStore().load()["skip_masks"] == [] and dialog.isVisible()


def test_skip_masks_reach_extract_and_are_told(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    dialog = settings(window)
    dialog.skip_masks.setPlainText(" *.exe \n\nmy file.*\n")
    dialog.accept()
    assert SettingsStore().load()["skip_masks"] == ["*.exe", "my file.*"]
    backend = window._backend
    assert isinstance(backend, Many)
    seen: list[list[str]] = []

    def fake(options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        seen.append(options.skip_masks)
        return Report(files_skipped=2, excluded=2)

    backend.extract = fake  # type: ignore[method-assign]
    window.flows.extract_now([folder / "a.rar"])
    qtbot.waitUntil(lambda: window.message is not None and window.message.isVisible())
    assert seen == [["*.exe", "my file.*"]]
    assert window.message is not None and window.message.text().startswith("2 files were skipped")


def test_default_application(qtbot, folder, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    said = folder / "said"
    program = folder / "xdg-mime"
    program.write_text(
        f'#!/bin/sh\necho "$@" >> "{said}"\n'
        f'[ "$3" = application/zip ] && echo {integration.DESKTOP_FILE}\nexit 0\n'
    )
    program.chmod(0o755)
    monkeypatch.setattr(integration, "_program", lambda: str(program))
    dialog = settings(start(qtbot, folder))
    qtbot.waitUntil(dialog.opens["application/zip"].isEnabled)
    assert [k for k, box in dialog.opens.items() if box.isChecked()] == ["application/zip"]
    dialog.opens["application/x-tar"].setChecked(True)
    dialog.opens["application/zip"].setChecked(False)
    dialog.accept()
    wanted = f"default {integration.DESKTOP_FILE} application/x-tar"
    qtbot.waitUntil(lambda: wanted in said.read_text())
    assert said.read_text().count("default i") == 1


def test_failed_jobs_are_logged_when_asked(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    backend = window._backend

    def fail(*args):  # type: ignore[no-untyped-def]
        raise ArchiveError(ErrorKind.BAD_ARCHIVE, "broken")

    backend.extract = fail  # type: ignore[method-assign,attr-defined]
    for on in (False, True):
        SettingsStore().save({"error_log": on})
        with qtbot.waitSignal(window.jobs.finished, timeout=5000):
            window.flows.extract_now([folder / "a.rar"])
        assert errorlog.log_file().exists() is on
    assert "BAD_ARCHIVE | extract | a.rar | broken" in errorlog.log_file().read_text()


@pytest.fixture
def system_theme(qapp):  # type: ignore[no-untyped-def]
    """The application is shared by all tests: leave it as it was."""
    yield
    apply_theme("system")


def test_dark_theme_is_applied_live_saved_and_undone(qtbot, folder, system_theme) -> None:  # type: ignore[no-untyped-def]
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    window = start(qtbot, folder)
    role = QPalette.ColorRole.Window
    before, style = app.palette().color(role), app.style().objectName()

    for theme, dark in (("dark", True), ("light", False)):
        dialog = settings(window)
        dialog.theme.setCurrentIndex(dialog.theme.findData(theme))
        dialog.accept()
        assert (app.palette().color(role).lightness() < 128) is dark
        assert SettingsStore().load()["theme"] == theme

    dialog = settings(window)
    dialog.theme.setCurrentIndex(dialog.theme.findData("system"))
    dialog.accept()
    assert app.palette().color(role) == before
    assert app.style().objectName() == style


def test_the_stored_theme_is_applied_at_start(qapp, system_theme) -> None:  # type: ignore[no-untyped-def]
    SettingsStore().save({"theme": "dark"})
    apply_theme()
    assert qapp.palette().color(QPalette.ColorRole.Window).lightness() < 128


def test_export_and_import_through_the_menu(qtbot, folder, system_theme) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    store, places = SettingsStore(), PlacesStore()
    places.add_favorite("New", "/new")
    store.save({"toolbar": ["test"], "columns": ["type"], "show_hidden": True, "theme": "dark"})
    actions = {a.text(): a for a in window.findChildren(QAction)}
    target = folder / "out.json"
    actions["Export settings…"].trigger()
    window.file_dialog.fileSelected.emit(str(target))
    assert target.is_file()

    store.save({"toolbar": ["add"], "columns": [], "show_hidden": False, "theme": "system"})
    window.toolbar_layout.apply()
    window.columns.reload()
    places.set_favorites([{"name": "Old", "path": "/old"}])
    window.favorites.reload()
    actions["Import settings…"].trigger()
    window.file_dialog.fileSelected.emit(str(target))
    assert store.load()["toolbar"] == ["add"]  # nothing before the answer
    next(b for b in window.message.buttons() if "Yes" in b.text().replace("&", "")).click()

    assert store.load()["toolbar"] == ["test"]
    assert window.toolbar.actions() == [window.test_action]
    assert window.hidden_action.isChecked()
    assert "type" in window.columns._hidden
    assert [a.text() for a in window.favorites.favorite_actions] == ["New"]
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    assert app.palette().color(QPalette.ColorRole.Window).lightness() < 128
