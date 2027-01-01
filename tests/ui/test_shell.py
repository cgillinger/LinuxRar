"""The command line and the jobs a file manager starts."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox
from test_commands import Fake, License

from day41.backends.base import Capability
from day41.core.models import ErrorKind
from day41.core.operations import Report
from day41.license.api import LicenseState
from day41.ui.main_window import MainWindow
from day41.ui.shell import Action, ShellJob, one_per_set, parse_arguments


@pytest.fixture
def backend():  # type: ignore[no-untyped-def]
    fake = Fake()
    fake.extracted = []
    plain = fake.extract

    def extract(options, progress, control, on_conflict):  # type: ignore[no-untyped-def]
        fake.extracted.append(options)
        return plain(options, progress, control, on_conflict)

    fake.extract = extract
    yield fake
    fake.go.set()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name in ("a.rar", "b.rar", "notes.txt", "-x.rar"):
        (tmp_path / name).write_bytes(b"x")
    return tmp_path


@pytest.fixture
def launch(qtbot, backend):  # type: ignore[no-untyped-def]
    windows = []

    def go(action, *files, day: int = 1) -> MainWindow:  # type: ignore[no-untyped-def]
        window = MainWindow(backend, license_service=License(LicenseState(False, day=day)))
        qtbot.addWidget(window)
        windows.append(window)
        window.show()
        ShellJob(window, action, list(files)).start()
        return window

    yield go
    backend.go.set()
    for window in windows:
        window.jobs.cancel()
        window.wait_for_jobs(5)


def closed(qtbot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_parsing(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    assert parse_arguments([]) == (None, [])
    assert parse_arguments([""]) == (None, [])
    for action in Action:
        parsed = parse_arguments([f"--{action.value}", "--", "-p-", "--test", "a b\n.rar"])
        assert parsed == (action, [tmp_path / n for n in ("-p-", "--test", "a b\n.rar")])
    for wrong in (["--test"], ["--extract", "--test", "x"], ["-style", "x"]):
        with pytest.raises(SystemExit):
            parse_arguments(wrong)


def test_one_per_set(tmp_path) -> None:  # type: ignore[no-untyped-def]
    names = ["s.part02.rar", "s.part01.rar", "other.part2.rar", "a.rar", "a.rar"]
    found = one_per_set([tmp_path / n for n in names])
    assert [p.name for p in found] == ["s.part01.rar", "other.part2.rar", "a.rar"]


def test_open(qtbot, launch, folder) -> None:  # type: ignore[no-untyped-def]
    window = launch(None, folder / "a.rar")
    qtbot.waitUntil(lambda: window.archive == str(folder / "a.rar"))
    assert window.isVisible() and window.notice.isHidden()


@pytest.mark.parametrize(("version", "told"), [((7, 1), "rar 7.01 is installed"), (None, None)])
def test_outdated_engine(qtbot, launch, backend, folder, version, told) -> None:  # type: ignore[no-untyped-def]
    asked = []

    def outdated_engine() -> tuple[int, int] | None:
        asked.append(True)
        return version

    backend.outdated_engine = outdated_engine
    window = launch(None, folder / "a.rar")
    qtbot.waitUntil(lambda: bool(asked) and window.archive == str(folder / "a.rar"))
    if told:
        qtbot.waitUntil(lambda: not window.notice.isHidden())
        assert told in window.notice_label.text()
    else:
        qtbot.wait(100)  # for the answer to reach the window
        assert window.notice.isHidden()


@pytest.mark.parametrize("action", [Action.EXTRACT_HERE, Action.EXTRACT_TO_FOLDER])
def test_extract_without_questions(qtbot, launch, backend, folder, action) -> None:  # type: ignore[no-untyped-def]
    # Day 50 without a key: extracting still works.
    window = launch(action, folder / "a.rar", folder / "-x.rar", day=50)
    closed(qtbot, window)
    wanted = [folder, folder]
    if action is Action.EXTRACT_TO_FOLDER:
        wanted = [folder / "a", folder / "-x"]
    assert [o.destination for o in backend.extracted] == wanted
    assert all(o.entries is None for o in backend.extracted)


@pytest.mark.parametrize("answer", ["ok", "cancel"])
def test_extract_dialog(qtbot, launch, backend, folder, answer) -> None:  # type: ignore[no-untyped-def]
    window = launch(Action.EXTRACT, folder / "a.rar")
    qtbot.waitUntil(lambda: window.extract_dialog is not None)
    if answer == "ok":
        window.extract_dialog.accept()
    else:
        window.extract_dialog.reject()
    closed(qtbot, window)
    assert len(backend.extracted) == (answer == "ok")


def test_test_closes_after_the_answer(qtbot, launch, backend, folder) -> None:  # type: ignore[no-untyped-def]
    window = launch(Action.TEST, folder / "a.rar", folder / "b.rar")
    qtbot.waitUntil(lambda: window.message is not None)
    assert window.isVisible() and window.message.text() == "No errors found"
    window.message.accept()
    closed(qtbot, window)
    assert [c[0] for c in backend.calls] == ["test", "test"]


def test_errors_stay_open(qtbot, launch, backend, folder) -> None:  # type: ignore[no-untyped-def]
    backend.report = Report(worst=ErrorKind.CHECKSUM, problems=["bad"])
    window = launch(Action.EXTRACT_HERE, folder / "a.rar")
    qtbot.waitUntil(lambda: window.message is not None)
    window.message.accept()
    qtbot.wait(100)
    assert window.isVisible()


def test_missing_file(qtbot, launch, backend, folder) -> None:  # type: ignore[no-untyped-def]
    window = launch(Action.TEST, folder / "gone.rar")
    qtbot.waitUntil(lambda: window.message is not None)
    assert "gone.rar" in window.message.text() and window.isVisible()
    assert not backend.calls


@pytest.mark.parametrize("answer", ["ok", "cancel"])
def test_add_dialog(qtbot, launch, backend, folder, answer) -> None:  # type: ignore[no-untyped-def]
    window = launch(Action.ADD, folder / "notes.txt")
    qtbot.waitUntil(lambda: window.add_dialog is not None)
    dialog: QDialog = window.add_dialog
    assert dialog.archive_path() == folder / "notes.rar"
    buttons = dialog.findChild(QDialogButtonBox)
    button = QDialogButtonBox.StandardButton
    buttons.button(button.Ok if answer == "ok" else button.Cancel).click()
    closed(qtbot, window)
    assert len(backend.calls) == (answer == "ok")


def test_add_to_name(qtbot, launch, backend, folder) -> None:  # type: ignore[no-untyped-def]
    window = launch(Action.ADD_TO_NAME, folder / "notes.txt", folder / "-x.rar")
    closed(qtbot, window)
    options = backend.calls[0][1]
    assert options.archive == folder / f"{folder.name}.rar"
    assert options.sources == [folder / "notes.txt", folder / "-x.rar"]


def test_add_to_itself_gets_another_name(qtbot, launch, backend, folder) -> None:  # type: ignore[no-untyped-def]
    closed(qtbot, launch(Action.ADD_TO_NAME, folder / "a.rar"))
    assert backend.calls[0][1].archive == folder / "a_new.rar"


@pytest.mark.parametrize("yes", [True, False])
def test_add_to_existing_asks(qtbot, launch, backend, folder, yes) -> None:  # type: ignore[no-untyped-def]
    (folder / "notes.rar").write_bytes(b"x")
    window = launch(Action.ADD_TO_NAME, folder / "notes.txt")
    qtbot.waitUntil(lambda: window.message is not None)
    role = QMessageBox.ButtonRole.YesRole if yes else QMessageBox.ButtonRole.NoRole
    next(b for b in window.message.buttons() if window.message.buttonRole(b) == role).click()
    closed(qtbot, window)
    assert len(backend.calls) == yes


def test_reminder_after_the_period(qtbot, launch, backend, folder) -> None:  # type: ignore[no-untyped-def]
    window = launch(None, folder, day=41)
    qtbot.waitUntil(lambda: window.message is not None)
    assert "license" in window.message.text()
    window.message.reject()
    assert window.isVisible()
    # A job from the file manager runs without it.
    window = launch(Action.ADD_TO_NAME, folder / "notes.txt", day=41)
    closed(qtbot, window)
    assert window.message is None and backend.calls


@pytest.mark.parametrize("action", [None, Action.ADD])
def test_without_rar(qtbot, launch, backend, folder, action) -> None:  # type: ignore[no-untyped-def]
    backend.capabilities = Capability.LIST | Capability.TEST | Capability.EXTRACT
    window = launch(action, folder / "notes.txt" if action else folder)
    url = "https://www.rarlab.com/download.htm"
    if action is None:
        qtbot.waitUntil(lambda: url in window.notice_label.text())
    else:
        qtbot.waitUntil(lambda: window.message is not None)
        assert url in window.message.text()
    assert window.isVisible()


def test_stays_open_for_shut_down_when_done(qtbot, launch, folder) -> None:  # type: ignore[no-untyped-def]
    window = launch(Action.EXTRACT_HERE, folder / "a.rar")
    asked: list[str] = []
    window._power = asked.append  # never the real command
    window.when_done = "shutdown"
    qtbot.waitUntil(lambda: window.countdown is not None, timeout=5000)
    qtbot.wait(100)
    assert window.isVisible() and asked == []
    window.countdown.reject()
    assert asked == []


def test_menus_are_directly_in_the_right_click_menu() -> None:
    folder = Path(__file__).parents[2] / "data" / "servicemenus"
    menus = {
        path.name.split(".")[-2]: path.read_text(encoding="utf-8")
        for path in folder.glob("*.desktop")
    }
    assert set(menus) == {"extract", "add"}
    for text in menus.values():
        # KIO puts a submenu without this under Actions.
        assert "\nX-KDE-Priority=TopLevel\n" in text


def _actions(text: str) -> list[str]:
    return next(
        line[len("Actions=") :].rstrip(";").split(";")
        for line in text.splitlines()
        if line.startswith("Actions=")
    )


def test_menus_never_show_together_and_keep_their_order() -> None:
    """KIO sorts one file's actions by key name and shows a file only when every
    selected file matches its MimeType, so the six commands live in the archive file
    and the Add file steps aside for every archive type."""
    folder = Path(__file__).parents[2] / "data" / "servicemenus"
    extract = (folder / "io.github.cgillinger.day41.extract.desktop").read_text(encoding="utf-8")
    add = (folder / "io.github.cgillinger.day41.add.desktop").read_text(encoding="utf-8")
    actions = _actions(extract)
    assert actions == sorted(actions)
    assert [a.lstrip("0123456789") for a in actions] == [
        "extract",
        "extractHere",
        "extractToFolder",
        "test",
        "add",
        "addToName",
    ]
    for action in actions:
        assert f"[Desktop Action {action}]" in extract
    archive_types = next(line for line in extract.splitlines() if line.startswith("MimeType="))
    archive_types = set(archive_types[len("MimeType=") :].rstrip(";").split(";"))
    excluded = next(line for line in add.splitlines() if line.startswith("ExcludeServiceTypes="))
    assert set(excluded[len("ExcludeServiceTypes=") :].split(",")) == archive_types
    assert [a.lstrip("0123456789") for a in _actions(add)] == ["add", "addToName"]


def test_package_installs_the_menu_for_nautilus() -> None:
    spec = (Path(__file__).parents[2] / "packaging" / "day41.spec").read_text(encoding="utf-8")
    assert "\ninstall -Dpm0644 data/nautilus/day41_menu.py " in spec
    assert "\n%{_datadir}/nautilus-python/extensions/day41_menu.py\n" in spec


@pytest.mark.parametrize("way", ["escape", "close"])
def test_reminder_is_shown_once_and_can_be_put_away(qtbot, launch, folder, way) -> None:  # type: ignore[no-untyped-def]
    window = launch(None, folder, day=41)
    qtbot.waitUntil(lambda: window.message is not None)
    box = window.message
    assert "&Import key…" in [b.text() for b in box.buttons()]
    if way == "escape":
        qtbot.keyClick(box, Qt.Key.Key_Escape)
    else:
        box.close()
    assert not box.isVisible() and QApplication.activeModalWidget() is None
    window.message = None
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(folder / "a.rar")
    qtbot.wait(100)  # for a reminder that should not come
    assert window.message is None
