"""The menu in GNOME's Files, tested without Nautilus or gi."""

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from day41.core.formats import stem
from day41.ui.flows import suggested_archive
from day41.ui.shell import Action, parse_arguments

DATA = Path(__file__).parents[2] / "data"
ZIP = "application/zip"
TEXT = "text/plain"


def _load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("nautilus_day41", DATA / "nautilus/day41_menu.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


menu = _load()


@pytest.fixture(autouse=True)
def english(monkeypatch):  # type: ignore[no-untyped-def]
    for variable in ("LANGUAGE", "LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")


def actions(items):  # type: ignore[no-untyped-def]
    return [action for _, action in items]


def labels(items):  # type: ignore[no-untyped-def]
    return [label for label, _ in items]


class Info:
    def __init__(self, path, mime=ZIP, scheme="file", folder=False):  # type: ignore[no-untyped-def]
        self.path, self.mime, self.scheme, self.folder = path, mime, scheme, folder

    def get_uri_scheme(self):  # type: ignore[no-untyped-def]
        return self.scheme

    def get_location(self):  # type: ignore[no-untyped-def]
        return self

    def get_path(self):  # type: ignore[no-untyped-def]
        return self.path

    def get_mime_type(self):  # type: ignore[no-untyped-def]
        return self.mime

    def is_directory(self):  # type: ignore[no-untyped-def]
        return self.folder


def test_archives_get_extract_and_test_before_add() -> None:
    items = menu.items_for([("/d/a.zip", ZIP), ("/d/b.rar", "application/vnd.rar")], None)
    assert actions(items) == [
        "extract",
        "extract-here",
        "extract-to-folder",
        "test",
        "add",
        "add-to-name",
    ]
    assert labels(items)[2] == "Extract to a folder named after the archive"


@pytest.mark.parametrize(
    "other", [TEXT, "inode/directory", "application/epub+zip", "image/svg+xml-compressed"]
)
def test_mixed_selection_can_only_be_added(other) -> None:  # type: ignore[no-untyped-def]
    items = menu.items_for([("/d/a.zip", ZIP), ("/d/b", other)], None)
    assert actions(items) == ["add", "add-to-name"]


@pytest.mark.parametrize(
    "file",
    [
        Info("/run/x.zip", scheme="smb"),
        Info("/x.zip", scheme="trash"),
        Info(None),
    ],
)
def test_nothing_for_what_is_not_a_local_file(file) -> None:  # type: ignore[no-untyped-def]
    assert menu.selection([Info("/d/a.zip"), file]) == []
    assert menu.items_for(menu.selection([file]), None) == []


def test_selection_of_local_files() -> None:
    files = [Info("/d/a.zip"), Info("/d/dir.zip", folder=True)]
    assert menu.selection(files) == [("/d/a.zip", ZIP), ("/d/dir.zip", "inode/directory")]


def test_one_archive_is_named_in_the_labels() -> None:
    items = menu.items_for([("/d/photos.tar.gz", ZIP)], "photos.tar.gz")
    assert 'Extract to "photos/"' in labels(items)
    assert 'Add to "photos.tar.rar"' in labels(items)


@pytest.mark.parametrize(
    ("name", "folder"),
    [("notes.txt", False), (".hidden", False), ("my.folder", True), ("photos.tar.gz", False)],
)
def test_added_name_is_the_one_day41_uses(name, folder) -> None:  # type: ignore[no-untyped-def]
    mime = "inode/directory" if folder else TEXT
    items = menu.items_for([(f"/d/{name}", mime)], name)
    target = suggested_archive([(Path("/d", name), folder)], "/d", []).name
    assert labels(items)[-1] == f'Add to "{target}"'


def test_an_archive_is_not_promised_to_be_added_to_itself() -> None:
    assert labels(menu.items_for([("/d/a.rar", ZIP)], "a.rar"))[-1] == 'Add to "a__new.rar"'
    items = menu.items_for([("/d/a.part1.rar", ZIP)], "a.part1.rar")
    assert labels(items)[-1] == 'Add to "a__new.part1.rar"'


@pytest.mark.parametrize("name", ["a_b", "a b", "a \"b\" 'c'", "a\nb", "--help", "a{name}"])
def test_hostile_names_stay_text_in_labels(name) -> None:  # type: ignore[no-untyped-def]
    items = menu.items_for([(f"/d/{name}.zip", ZIP)], f"{name}.zip")
    shown = name.replace("_", "__")
    assert f'Extract to "{shown}/"' in labels(items)
    assert f'Add to "{shown}.rar"' in labels(items)


def test_name_that_is_not_utf8_can_be_shown() -> None:
    for label in labels(menu.items_for([("/d/a\udcff.zip", ZIP)], "a\udcff.zip")):
        label.encode("utf-8")


@pytest.mark.parametrize(
    ("variables", "expected"),
    [
        ({"LANG": "sv_SE.UTF-8"}, "Packa upp här"),
        ({"LANGUAGE": "sv:en", "LANG": "en_US.UTF-8"}, "Packa upp här"),
        ({"LANGUAGE": "en", "LANG": "sv_SE.UTF-8"}, "Extract Here"),
    ],
)
def test_language(monkeypatch, variables, expected) -> None:  # type: ignore[no-untyped-def]
    for variable, value in variables.items():
        monkeypatch.setenv(variable, value)
    assert labels(menu.items_for([("/d/a.zip", ZIP)], "a.zip"))[1] == expected


@pytest.mark.parametrize("action", list(Action))
def test_command_is_one_day41_understands(action) -> None:  # type: ignore[no-untyped-def]
    paths = ["/d/--help", "/d/a b;$(x)\n.zip"]
    command = menu.command(action.value, paths)
    assert command == ["day41", f"--{action.value}", "--", *paths]
    assert parse_arguments(command[1:]) == (action, [Path(p) for p in paths])


def test_mirrors_dolphin_and_day41() -> None:
    extract = (DATA / "servicemenus/io.github.cgillinger.day41.extract.desktop").read_text(
        encoding="utf-8"
    )
    types = re.search(r"^MimeType=(.*)$", extract, re.M).group(1)
    assert menu.ARCHIVE_TYPES == set(types.strip(";").split(";"))
    for english, swedish in menu.SWEDISH.items():
        if f"\nName={english}\n" in extract:
            assert f"\nName={english}\nName[sv]={swedish}\n" in extract
    for name in ("a.tar.zst", "a.part2.rar", "a.zip.001", "A.TGZ", "a.txt", "a.docx"):
        assert menu.stem(name) == stem(name)


class Widget:
    """Stands in for Nautilus.Menu and Nautilus.MenuItem."""

    def __init__(self, **properties):  # type: ignore[no-untyped-def]
        self.__dict__.update(properties)
        self.items: list[Widget] = []

    def append_item(self, item):  # type: ignore[no-untyped-def]
        self.items.append(item)

    def set_submenu(self, submenu):  # type: ignore[no-untyped-def]
        self.submenu = submenu

    def connect(self, _signal, handler, *arguments):  # type: ignore[no-untyped-def]
        self.activate = lambda: handler(self, *arguments)


def test_menu_provider_with_a_stand_in_for_nautilus(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    repository = ModuleType("gi.repository")
    repository.GObject = SimpleNamespace(GObject=type("GObject", (), {}))
    repository.Nautilus = SimpleNamespace(
        MenuProvider=type("MenuProvider", (), {}), Menu=Widget, MenuItem=Widget
    )
    gi = ModuleType("gi")
    gi.repository = repository
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    module = _load()
    started = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: started.append((a, k)))
    provider = module.Day41Menu()

    (top,) = provider.get_file_items([Info("/d/a b.zip")])
    assert top.label == "Day 41"
    top.submenu.items[1].activate()
    assert started == [
        ((["day41", "--extract-here", "--", "/d/a b.zip"],), {"start_new_session": True})
    ]
    assert provider.get_file_items([Info("/d/a.zip", scheme="smb")]) == []
