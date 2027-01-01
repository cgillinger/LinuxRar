"""The Time tab of the Add dialog."""

from PySide6.QtCore import QDateTime

from day41.core.formats import RAR, ZIP
from day41.core.profiles import clean_settings
from day41.ui.add_dialog import AddDialog
from day41.ui.profiles import apply_settings, read_settings


def make(qtbot, tmp_path, **more):  # type: ignore[no-untyped-def]
    dialog = AddDialog(tmp_path / "n.rar", [tmp_path / "x"], str(tmp_path), **more)
    qtbot.addWidget(dialog)
    return dialog


def test_time_tab_options(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dialog = make(qtbot, tmp_path)
    plain = dialog.options()
    assert plain.newer_than is None and plain.older_than is None
    assert not (plain.whole_seconds or plain.keep_archive_time or plain.newest_archive_time)
    assert not dialog.newer_number.isEnabled()
    dialog.delete.setChecked(True)
    dialog.newer_age.setChecked(True)
    assert dialog.newer_number.isEnabled() and not dialog.delete.isChecked()
    dialog.newer_number.setValue(15)
    dialog.older_age.setChecked(True)
    dialog.older_number.setValue(2)
    dialog.older_unit.setCurrentIndex(dialog.older_unit.findData("h"))
    dialog.precision.setCurrentIndex(1)
    dialog.newer.setChecked(True)
    when = QDateTime.fromString("2020-03-04 05:06:07", "yyyy-MM-dd HH:mm:ss")
    dialog.newer_date.setDateTime(when)
    dialog.keep_time.setChecked(True)
    dialog.newest_time.setChecked(True)
    options = dialog.options()
    assert (options.newer_than, options.older_than) == ("15d", "2h")
    assert options.whole_seconds and options.newer_than_ns == when.toSecsSinceEpoch() * 10**9
    assert options.newest_archive_time and not options.keep_archive_time
    dialog.keep_time.setChecked(True)
    assert not dialog.newest_time.isChecked()


def test_time_settings_in_profiles(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dialog = make(qtbot, tmp_path)
    dialog.older_age.setChecked(True)
    dialog.older_number.setValue(7)
    dialog.older_unit.setCurrentIndex(2)
    dialog.precision.setCurrentIndex(1)
    dialog.keep_time.setChecked(True)
    saved = read_settings(dialog)
    assert clean_settings(saved) == saved
    other = make(qtbot, tmp_path)
    apply_settings(other, saved)
    options = other.options()
    assert options.older_than == "7m" and options.newer_than is None
    assert options.whole_seconds and options.keep_archive_time


def test_rar_only_time_settings(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dialog = make(qtbot, tmp_path, formats=(RAR, ZIP))
    dialog.older_age.setChecked(True)
    dialog.keep_time.setChecked(True)
    dialog.format.setCurrentIndex(1)
    assert not dialog.older_number.isEnabled() and not dialog.keep_time.isEnabled()
    options = dialog.options()
    assert options.older_than is None and not options.keep_archive_time
