"""Tools → Wizard: every path ends in the same backend calls as the dialogs."""

import zipfile
from pathlib import Path

import pytest
from PySide6.QtWidgets import QWizard
from test_commands import done, load
from test_editing import Editor

from day41.backends.libarchive.backend import LibarchiveBackend
from day41.backends.rar.backend import RarBackend
from day41.backends.router import Backends
from day41.backends.sevenzip.backend import SevenZipBackend
from day41.core.formats import CREATABLE, RAR, ZIP, Format
from day41.core.operations import CreateOptions, ExtractOptions, Overwrite, PathMode, UpdateMode
from day41.ui.main_window import MainWindow
from day41.ui.wizard import Wizard


class Backend(Editor):
    creatable: tuple[Format, ...] = CREATABLE

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix in (".rar", ".zip")


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    disk = tmp_path / "disk"
    (disk / "folder").mkdir(parents=True)
    (disk / "folder" / "inner.txt").write_text("in")
    (disk / "n.txt").write_text("note")
    (disk / "a.rar").write_bytes(b"rar")
    backend = Backend()
    made = MainWindow(backend, temp_root=tmp_path / "temp")
    made.backend, made.disk = backend, disk
    qtbot.addWidget(made)
    made.show()
    load(qtbot, made, disk)
    yield made
    made.wait_for_jobs(5)
    made.temp.close()


def open_wizard(window) -> Wizard:  # type: ignore[no-untyped-def]
    window.wizard_action.trigger()
    wizard = window.findChildren(Wizard)[-1]
    assert wizard.isVisible()
    return wizard


def step(wizard: Wizard, page: object) -> None:
    wizard.next()
    assert wizard.currentPage() is page, wizard.currentPage().error.text()


def finish(qtbot, window, wizard: Wizard, kind: str = "create") -> None:  # type: ignore[no-untyped-def]
    wizard.button(QWizard.WizardButton.FinishButton).click()
    assert not wizard.isVisible()
    # Creating and adding look at the archive first, in the background.
    if kind:
        qtbot.waitUntil(lambda: bool(calls(window, kind)))
    done(qtbot, window)
    window.wait_for_jobs()


def calls(window, kind):  # type: ignore[no-untyped-def]
    return [value for name, value in window.backend.calls if name == kind]


def to_name(window, sources: list[Path], folders: bool = False) -> Wizard:
    wizard = open_wizard(window)
    wizard.start.create_choice.setChecked(True)
    step(wizard, wizard.files_page)
    wizard.files_page.add([str(p) for p in sources], folders=folders)
    step(wizard, wizard.name_page)
    return wizard


def test_wizard_is_in_the_menu_and_on_the_toolbar(window) -> None:  # type: ignore[no-untyped-def]
    tools = window.menuBar().actions()[2].menu()
    assert window.wizard_action in tools.actions()
    assert window.wizard_action in window.toolbar.actions()
    assert not window.wizard_action.icon().isNull()


def test_unpack_goes_to_a_folder_named_after_the_archive(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = open_wizard(window)
    step(wizard, wizard.unpack_page)
    wizard.next()
    assert wizard.currentPage() is wizard.unpack_page  # nothing chosen yet
    wizard.unpack_page.archive.set_path(str(window.disk / "a.rar"))
    step(wizard, wizard.destination_page)
    assert wizard.destination_page.destination.path() == str(window.disk / "a")
    step(wizard, wizard.summary_page)
    finish(qtbot, window, wizard, "extract")
    (job,) = calls(window, "extract")
    assert isinstance(job, ExtractOptions)
    assert (job.archive, job.destination) == (window.disk / "a.rar", window.disk / "a")
    assert job.entries is None
    assert job.overwrite is Overwrite.ASK and job.path_mode is PathMode.RELATIVE


def test_unpack_a_real_zip(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    archive = tmp_path / "real.zip"
    with zipfile.ZipFile(archive, "w") as made:
        made.writestr("sub/hello.txt", "hello")
    backend = Backends(RarBackend(), SevenZipBackend(), LibarchiveBackend())
    if not backend.can_open(archive):
        pytest.skip("no engine that reads ZIP")
    window = MainWindow(backend, temp_root=tmp_path / "temp")
    qtbot.addWidget(window)
    window.show()
    wizard = open_wizard(window)
    step(wizard, wizard.unpack_page)
    wizard.unpack_page.archive.set_path(str(archive))
    step(wizard, wizard.destination_page)
    wizard.destination_page.destination.setText("out")  # relative: beside the archive
    step(wizard, wizard.summary_page)
    finish(qtbot, window, wizard, "")  # a real engine records no calls
    qtbot.waitUntil(lambda: (tmp_path / "out" / "sub" / "hello.txt").exists())
    assert (tmp_path / "out" / "sub" / "hello.txt").read_text() == "hello"
    window.temp.close()


def test_create_with_default_options(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    sources = [window.disk / "n.txt", window.disk / "a.rar"]
    wizard = to_name(window, sources)
    assert wizard.name_page.chosen == RAR
    assert wizard.name_page.name.path() == str(window.disk / "disk.rar")
    step(wizard, wizard.options_page)
    step(wizard, wizard.summary_page)
    finish(qtbot, window, wizard)
    ((job, _),) = calls(window, "create")
    assert job == CreateOptions(window.disk / "disk.rar", sources)


def test_create_with_level_volumes_and_password(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = to_name(window, [window.disk / "folder"], folders=True)
    wizard.name_page.name.setText("packed")
    step(wizard, wizard.options_page)
    options = wizard.options_page
    options.level.setCurrentIndex(5)
    options.split.setChecked(True)
    options.volume_size.setText("1,5")
    options.encrypt.setChecked(True)
    options.password.setText("s3cret-word")
    wizard.next()
    assert options.error.text() == "The passwords do not match."
    options.repeat.setText("s3cret-word")
    step(wizard, wizard.summary_page)
    assert "s3cret" not in wizard.summary_page.text.toPlainText()
    finish(qtbot, window, wizard)
    ((job, files),) = calls(window, "create")
    assert job.archive == window.disk / "packed.rar"
    assert (job.level, job.volume_bytes, job.password) == (5, 1536 * 1024, "s3cret-word")
    assert files == ["folder/inner.txt"]


def test_create_zip_leaves_rar_settings_out(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = to_name(window, [window.disk / "n.txt"])
    wizard.name_page.format.setCurrentIndex(CREATABLE.index(ZIP))
    assert wizard.name_page.name.path() == str(window.disk / "n.zip")
    step(wizard, wizard.options_page)
    options = wizard.options_page
    assert options.split.isEnabled() and not options.split.isChecked()
    step(wizard, wizard.summary_page)
    finish(qtbot, window, wizard)
    ((job, _),) = calls(window, "create")
    assert job.archive == window.disk / "n.zip" and job.volume_bytes is None


def test_create_over_an_existing_archive_asks_first(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = to_name(window, [window.disk / "n.txt"])
    wizard.name_page.name.setText("a.rar")
    step(wizard, wizard.options_page)
    step(wizard, wizard.summary_page)
    wizard.button(QWizard.WizardButton.FinishButton).click()
    qtbot.waitUntil(lambda: window.message is not None)
    assert "a.rar already exists" in window.message.text()
    window.message.reject()
    assert not calls(window, "create")


def test_add_to_an_existing_archive(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = open_wizard(window)
    wizard.start.add_choice.setChecked(True)
    step(wizard, wizard.add_page)
    wizard.add_page.archive.set_path(str(window.disk / "a.tar.gz"))
    wizard.next()
    assert wizard.currentPage() is wizard.add_page
    wizard.add_page.archive.set_path(str(window.disk / "a.rar"))
    step(wizard, wizard.files_page)
    wizard.next()
    assert wizard.currentPage() is wizard.files_page  # no files yet
    sources = [window.disk / "n.txt", window.disk / "folder" / "inner.txt"]
    wizard.files_page.add([str(p) for p in sources])
    step(wizard, wizard.summary_page)
    finish(qtbot, window, wizard)
    ((job, _),) = calls(window, "create")
    assert job == CreateOptions(window.disk / "a.rar", sources)
    assert job.update_mode is UpdateMode.ADD_REPLACE


def test_add_never_creates_a_missing_archive(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = open_wizard(window)
    wizard.start.add_choice.setChecked(True)
    step(wizard, wizard.add_page)
    wizard.add_page.archive.set_path(str(window.disk / "gone.rar"))
    step(wizard, wizard.files_page)
    wizard.files_page.add([str(window.disk / "n.txt")])
    step(wizard, wizard.summary_page)
    wizard.button(QWizard.WizardButton.FinishButton).click()
    qtbot.waitUntil(lambda: window.message is not None)
    assert "gone.rar was not found" in window.message.text()
    assert not calls(window, "create")


def test_cancel_does_nothing(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    wizard = to_name(window, [window.disk / "n.txt"])
    step(wizard, wizard.options_page)
    wizard.options_page.encrypt.setChecked(True)
    wizard.options_page.password.setText("s3cret-word")
    wizard.options_page.repeat.setText("s3cret-word")
    step(wizard, wizard.summary_page)
    wizard.button(QWizard.WizardButton.CancelButton).click()
    assert not wizard.isVisible() and not wizard.options_page.password.text()
    qtbot.wait(100)
    assert not window.backend.calls and not window.jobs.busy
    assert not (window.disk / "n.rar").exists()


def test_hostile_names_are_escaped_and_passed_as_given(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    hostile = window.disk / "<i>x\u202egpj.exe\nnext.txt"
    hostile.write_text("x")
    wizard = to_name(window, [hostile])
    assert "\u202e" not in wizard.files_page.listed.item(0).text()
    assert "\u202e" not in wizard.name_page.name.text()
    step(wizard, wizard.options_page)
    step(wizard, wizard.summary_page)
    shown = wizard.summary_page.text.toPlainText()
    assert "\u202e" not in shown and "\\u202e" in shown and "\nnext" not in shown
    finish(qtbot, window, wizard)
    ((job, _),) = calls(window, "create")
    assert job.sources == [hostile]
    assert job.archive == window.disk / f"{hostile.stem}.rar"
