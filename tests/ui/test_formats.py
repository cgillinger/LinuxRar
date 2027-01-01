"""Formats other than RAR in the window and the dialogs."""

from pathlib import Path

import pytest
from test_commands import Fake, License

from day41.backends.base import Capability
from day41.core.disk import DiskEntry
from day41.core.formats import CREATABLE, RAR, SEVEN_ZIP, TAR_GZ, ZIP, Format
from day41.core.models import ArchiveListing
from day41.core.operations import CreateOptions, PathMode
from day41.core.profiles import ProfileStore, clean_settings
from day41.license.api import LicenseState
from day41.ui.add_dialog import AddDialog
from day41.ui.dialogs import default_name
from day41.ui.flows import one_per_set, volume_set
from day41.ui.main_window import MainWindow
from day41.ui.profiles import apply_settings, read_settings
from day41.ui.shell import Action, ShellJob

READING = Capability.LIST | Capability.TEST | Capability.EXTRACT


class Formats(Fake):
    """Reads everything; an archive can be changed only if it is a RAR."""

    creatable: tuple[Format, ...] = CREATABLE

    def __init__(self) -> None:
        super().__init__()
        self.capabilities = (
            Fake.capabilities | Capability.EDIT | Capability.COMMENT | Capability.LOCK
        )

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix in (".rar", ".zip", ".docx")

    def abilities(self, format_name: str) -> Capability:
        return self.capabilities if format_name == "RAR" else READING

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        listing = super().list_archive(archive, password)
        name = "RAR" if archive.suffix == ".rar" else "ZIP"
        return ArchiveListing(archive, name, listing.entries)


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    made = MainWindow(Formats(), license_service=License(LicenseState(False, day=1)))
    qtbot.addWidget(made)
    made.show()
    yield made
    made.wait_for_jobs(5)


def dialog_for(qtbot, path: Path, **more) -> AddDialog:  # type: ignore[no-untyped-def]
    dialog = AddDialog(path, [], str(path.parent), formats=CREATABLE, **more)
    qtbot.addWidget(dialog)
    return dialog


def choose(dialog: AddDialog, found: Format) -> None:
    dialog.format.setCurrentIndex(dialog.format.findData(found.name))


def test_format_and_name_follow_each_other(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = dialog_for(qtbot, tmp_path / "v1.2.rar")
    choose(dialog, TAR_GZ)
    assert dialog.name.path() == str(tmp_path / "v1.2.tar.gz")
    dialog.name.setText("v1.2")
    assert dialog.archive_path() == tmp_path / "v1.2.tar.gz"
    choose(dialog, ZIP)
    assert dialog.name.path() == "v1.2.zip"
    dialog.name.setText("x.tgz")
    assert dialog.chosen_format == TAR_GZ
    assert dialog.name.path() == "x.tgz" and dialog.archive_path() == tmp_path / "x.tgz"
    dialog.by_mask.setChecked(True)
    dialog.mask_edit.setText("{-1}")
    assert dialog.archive_path() == tmp_path / "x-1.tgz"


def test_settings_of_other_formats_stay_out(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = dialog_for(qtbot, tmp_path / "a.rar", lockable=True)
    for box in (dialog.recovery, dialog.solid, dialog.lock, dialog.versions, dialog.blake2):
        box.setChecked(True)
    dialog.mtime.setChecked(False)
    dialog.volume.setText("nonsense")
    dialog.store_only.setText("*.jpg")
    choose(dialog, TAR_GZ)
    assert not dialog.recovery.isEnabled() and not dialog.percent.isEnabled()
    assert dialog.mtime.isChecked() and not dialog.mtime.isEnabled()
    assert dialog.problem() == "" and not dialog.lock_archive
    options = dialog.options()
    plain = CreateOptions(options.archive, [])
    for name in ("recovery_percent", "keep_versions", "blake2", "solid", "store_only"):
        assert getattr(options, name) == getattr(plain, name)
    assert options.store_mtime and options.volume_bytes is None
    choose(dialog, RAR)
    assert dialog.percent.isEnabled() and not dialog.mtime.isChecked() and dialog.lock_archive


@pytest.mark.parametrize("kind", [ZIP, SEVEN_ZIP])
def test_volumes_without_recovery_for_zip_and_7z(qtbot, tmp_path: Path, kind) -> None:  # type: ignore[no-untyped-def]
    dialog = dialog_for(qtbot, tmp_path / "a.rar")
    dialog.volume.setText("5")
    dialog.recovery_volumes.setValue(2)
    choose(dialog, kind)
    assert dialog.volume.isEnabled() and not dialog.recovery_volumes.isEnabled()
    options = dialog.options()
    assert options.volume_bytes and options.recovery_volumes is None


def test_no_paths_falls_back(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = dialog_for(qtbot, tmp_path / "a.rar")
    dialog.paths.setCurrentIndex(dialog.paths.findData(PathMode.NONE.value))
    choose(dialog, SEVEN_ZIP)
    assert dialog.options().path_mode is PathMode.RELATIVE


def test_an_existing_archive_keeps_name_and_format(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = dialog_for(qtbot, tmp_path / "a.zip", existing=True)
    assert dialog.chosen_format == ZIP and not dialog.format.isEnabled()
    apply_settings(dialog, {"format": "7z"})
    assert dialog.chosen_format == ZIP and dialog.archive_path() == tmp_path / "a.zip"


def test_profiles_keep_the_format(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    dialog = dialog_for(qtbot, tmp_path / "a.rar")
    choose(dialog, ZIP)
    ProfileStore().add("zipped", read_settings(dialog), default=True)
    again = dialog_for(qtbot, tmp_path / "b.rar")
    assert again.chosen_format == ZIP and again.name.path() == str(tmp_path / "b.zip")
    backup = ProfileStore().get("Files backup")
    assert backup is not None
    apply_settings(again, backup.settings)
    assert again.options().recovery_percent is None
    assert clean_settings({"format": "ARJ"}) == {}


def test_names_and_sets(tmp_path: Path) -> None:
    assert default_name(Path("a.tar.gz")) == "a"
    assert default_name(Path("a.part1.exe")) == "a"
    parts = [tmp_path / f"x.7z.{n:03}" for n in (1, 2)]
    for part in parts:
        part.touch()
    assert one_per_set(parts[::-1]) == parts[:1]
    assert volume_set(parts[1]) == parts


def test_a_document_goes_to_its_program(qtbot, window, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "letter.docx"
    path.write_bytes(b"x")
    opened: list[DiskEntry] = []
    window._opener = opened.append
    entry = DiskEntry(path.name, str(path), False)
    with qtbot.waitSignal(window.listing_finished):
        window.open_path(path, activated=entry)
    assert opened == [entry] and not window.in_archive
    with qtbot.waitSignal(window.listing_finished):
        window.open_path(path)
    assert window.in_archive


def test_actions_follow_the_open_archive(qtbot, window, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    actions = (window.delete_action, window.comment_action, window.lock_action)
    for name, able in (("a.zip", False), ("a.rar", True)):
        (tmp_path / name).write_bytes(b"x")
        with qtbot.waitSignal(window.listing_finished):
            window.open_path(tmp_path / name)
        assert window.add_action.isEnabled() is able
        assert [a.isVisible() for a in actions] == [able] * 3


def test_an_existing_tar_is_added_to_after_asking(qtbot, window, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    target = tmp_path / "notes.tar.gz"
    target.write_bytes(b"old")
    window._backend.creatable = (TAR_GZ,)
    (tmp_path / "notes.txt").touch()
    ShellJob(window, Action.ADD_TO_NAME, [tmp_path / "notes.txt"]).start()
    qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
    assert "Your files will be added to it" in window.message.text()
    assert window.isVisible() and not window._backend.calls
    window.message.reject()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
    assert not window._backend.calls


@pytest.mark.parametrize(("name", "offered"), [("a.zip", False), ("a.rar", True)])
def test_rar_is_offered_only_for_rar(qtbot, tmp_path: Path, name: str, offered: bool) -> None:  # type: ignore[no-untyped-def]
    class Missing:
        def supported(self) -> bool:
            return True

        def missing(self) -> bool:
            return True

    window = MainWindow(Formats(), license_service=License(LicenseState(False, day=1)))
    qtbot.addWidget(window)
    window.installer = Missing()  # type: ignore[assignment]
    asked: list[object] = []
    window.offer_engine = asked.append  # type: ignore[method-assign]
    (tmp_path / name).write_bytes(b"x")
    with qtbot.waitSignal(window.listing_finished):
        ShellJob(window, None, [tmp_path / name]).start()
    assert bool(asked) is offered
    window.wait_for_jobs(5)
