import json
from pathlib import Path

import pytest

from day41.core import profiles
from day41.core.operations import AfterArchiving, UpdateMode
from day41.core.profiles import ProfileStore
from day41.ui.add_dialog import AddDialog


def dialog(qtbot, tmp_path: Path, existing: bool = False) -> AddDialog:  # type: ignore[no-untyped-def]
    made = AddDialog(tmp_path / "a.rar", [], str(tmp_path), existing=existing)
    qtbot.addWidget(made)
    return made


def test_built_in_profiles_without_a_file(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    d = dialog(qtbot, tmp_path)
    listed = [a.text() for a in d.profiles.menu.actions()]
    assert listed[-2:] == ["E-mail attachment", "Files backup"]
    next(a for a in d.profiles.menu.actions() if a.text() == "E-mail attachment").trigger()
    assert d.options().level == 5 and d.options().solid


def test_save_without_password_and_apply_as_default(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    d = dialog(qtbot, tmp_path)
    d.level.setCurrentIndex(1)
    d.exclude.setText("*.tmp")
    d.password.setText("hunter2-secret")
    d.repeat.setText("hunter2-secret")
    d.profiles.save_new()
    d.profiles.save_dialog.name.setText("Mine & <b>")
    d.profiles.save_dialog.default.setChecked(True)
    d.profiles.save_dialog.accept()
    text = profiles.default_path().read_text()
    assert "hunter2" not in text and "password" not in text
    again = dialog(qtbot, tmp_path)
    assert (again.options().level, again.options().exclude) == (1, ["*.tmp"])
    assert "Mine && <b>" in [a.text() for a in again.profiles.menu.actions()]


def test_organize_rename_default_delete(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    d = dialog(qtbot, tmp_path)
    d.profiles.organize()
    box = d.profiles.organize_dialog
    box.name.setText("Mail")
    box.rename_button.click()
    box.default_button.click()
    assert ProfileStore().default == "Mail"
    box.default_button.click()
    assert ProfileStore().default == ""
    box.delete_button.click()
    assert [p.name for p in ProfileStore().profiles] == ["Files backup"]


@pytest.mark.parametrize(
    "content",
    [b"{nonsense", b"[" * 100000, b'{"profiles": 3}', b'{"profiles": [{"name": 1}]}', b"\xff"],
)
def test_faulty_file_is_survived_and_kept(qtbot, tmp_path, content) -> None:  # type: ignore[no-untyped-def]
    path = profiles.default_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    d = dialog(qtbot, tmp_path)
    assert path.read_bytes() == content
    d.profiles.store.add("New", {"level": 1})
    assert path.with_name("profiles.json.bad-1").read_bytes() == content
    assert ProfileStore().get("New") is not None


def test_values_are_checked_one_by_one() -> None:
    raw = {"level": True, "threads": 65, "solid": 1, "percent": 7, "password": "x", "a": "b"}
    assert profiles.clean_settings(raw) == {"percent": 7}


def test_a_profile_cannot_delete_what_it_leaves_out(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = profiles.default_path()
    path.parent.mkdir(parents=True)
    settings = {"delete": True, "delete_mode": "wipe", "mode": UpdateMode.FRESHEN.value}
    path.write_text(json.dumps({"default": "x", "profiles": [{"name": "x", "settings": settings}]}))
    d = dialog(qtbot, tmp_path)
    assert d.options().update_mode is UpdateMode.FRESHEN
    assert d.options().after is AfterArchiving.KEEP and not d.delete.isChecked()


def test_failed_save_leaves_the_file(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    store = ProfileStore(tmp_path / "p.json")
    store.add("one", {})
    before = store.path.read_bytes()

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(profiles.os, "replace", fail)
    with pytest.raises(OSError):
        store.add("two", {})
    assert store.path.read_bytes() == before and list(tmp_path.iterdir()) == [store.path]
