"""Folder tree, disk list, root and address list."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.settings import ADDRESS_LENGTH, ADDRESSES, SettingsStore
from day41.ui.main_window import MainWindow
from day41.ui.navigation import mounted_volumes

ENTRIES = [
    ArchiveEntry("sub/inner/needle.txt", size=1),
    ArchiveEntry("other/file", size=1),
    ArchiveEntry("evil\u202edir\n/x", size=1),
    ArchiveEntry("top.txt", size=1),
]


class Fake:
    capabilities = 0

    def abilities(self, format_name: str) -> int:
        return self.capabilities

    creatable = ()

    def can_open(self, archive: Path) -> bool:
        return archive.suffix == ".rar"

    def list_archive(
        self, archive: Path, password: str | None = None, name_encoding: str = ""
    ) -> ArchiveListing:
        entries = [ArchiveEntry(f"{name_encoding}/x")] if name_encoding else ENTRIES
        return ArchiveListing(archive, "RAR", entries, name_encoding=name_encoding)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "a.rar").write_bytes(b"x")
    for name in ("docs/deep", "music", ".secret/inner", "R&D"):
        (tmp_path / name).mkdir(parents=True)
    return tmp_path


def start(qtbot, path: Path) -> MainWindow:  # type: ignore[no-untyped-def]
    from day41.backends.base import Capability

    backend = Fake()
    backend.capabilities = Capability.LIST
    window = MainWindow(backend)  # type: ignore[arg-type]
    qtbot.addWidget(window)
    window.show()
    wait(qtbot, window, lambda: window.open_path(path))
    return window


def wait(qtbot, window: MainWindow, action) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        action()


def current(window: MainWindow):  # type: ignore[no-untyped-def]
    tree = window.navigation.tree
    return tree.folders.itemFromIndex(tree.currentIndex())


def names(item) -> list[str]:  # type: ignore[no-untyped-def]
    return [item.child(r).text() for r in range(item.rowCount())]


def click(window: MainWindow, item) -> None:  # type: ignore[no-untyped-def]
    window.navigation.tree.clicked.emit(item.index())


def child(item, name: str):  # type: ignore[no-untyped-def]
    return item.child(names(item).index(name))


def test_tree_is_off_until_chosen_and_remembered(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    navigation = window.navigation
    assert navigation.tree.isHidden() and navigation.tree.folders.rowCount() == 0
    navigation.tree_action.trigger()
    assert not navigation.tree.isHidden()
    assert current(window).text() == folder.name
    assert SettingsStore().load()["folder_tree"] is True
    again = start(qtbot, folder)
    assert again.navigation.tree_action.isChecked() and current(again).text() == folder.name


def test_tree_follows_the_disk_and_navigates(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    window.navigation.tree_action.trigger()
    here = current(window)
    assert names(here) == ["docs", "music", "R&D"]
    wait(qtbot, window, lambda: click(window, child(here, "docs")))
    assert window.cwd == str(folder / "docs")
    assert current(window).text() == "docs" and names(current(window)) == ["deep"]
    wait(qtbot, window, window.go_up)
    assert current(window).text() == folder.name
    # The folders above are listed in the background and gain their siblings.
    parent = current(window).parent()
    qtbot.waitUntil(lambda: folder.name in names(parent), timeout=5000)
    # A new folder shows after the list is read again.
    (folder / "new").mkdir()
    wait(qtbot, window, window._relist)
    assert "new" in names(current(window))


def test_a_typed_slash_at_the_end_adds_no_folder(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, f"{folder}/")
    window.navigation.tree_action.trigger()
    assert current(window).text() == folder.name
    assert names(current(window)) == ["docs", "music", "R&D"]
    options = next(a.menu() for a in window.menuBar().actions() if a.text() == "Optio&ns")
    assert options.actions()[0] is window.navigation.tree_action  # type: ignore[union-attr]


def test_hidden_folders_follow_the_setting(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    window.navigation.tree_action.trigger()
    assert ".secret" not in names(current(window))
    window.hidden_action.trigger()
    assert ".secret" in names(current(window))
    window.hidden_action.trigger()
    assert ".secret" not in names(current(window))
    # Gone to all the same, the way there is shown.
    wait(qtbot, window, lambda: window.open_path(folder / ".secret" / "inner"))
    assert current(window).text() == "inner" and current(window).parent().text() == ".secret"


def test_tree_follows_an_archive(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    window.navigation.tree_action.trigger()
    wait(qtbot, window, lambda: window.open_path(folder / "a.rar"))
    root = current(window)
    assert root.text() == "a.rar"
    assert names(root) == ["evil\\u202edir\\u000a", "other", "sub"]
    click(window, child(root, "sub"))
    assert window.folder.path == "sub" and current(window).text() == "sub"
    window.navigate(window.folder.subfolder("inner"))  # type: ignore[arg-type]
    assert current(window).text() == "inner"
    window.go_back()
    assert current(window).text() == "sub"
    window.search.setText("needle")
    window.run_search()
    click(window, current(window))
    assert window.search.text() == "" and window.folder.path == "sub"
    window.hidden_action.trigger()
    assert current(window).text() == "sub"
    wait(qtbot, window, window._relist)
    assert current(window).text() == "sub"
    wait(qtbot, window, lambda: window.read_names_as("CP437"))
    assert names(current(window)) == ["CP437"]
    wait(qtbot, window, lambda: window.open_path(folder))
    assert current(window).text() == folder.name


def test_tree_switched_on_while_a_listing_is_under_way(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    with qtbot.waitSignal(window.listing_finished, timeout=5000):
        window.open_path(folder / "docs")
        window.navigation.tree_action.trigger()
    assert current(window).text() == "docs"


def test_root_in_both_modes(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    wait(qtbot, window, lambda: window.open_path(folder / "a.rar", inner="sub/inner"))
    window.navigation.root_action.trigger()
    assert window.in_archive and window.folder is window.tree.root
    wait(qtbot, window, lambda: window.open_path(folder))
    wait(qtbot, window, window.navigation.root_action.trigger)
    assert window.cwd == "/"


def test_disk_list(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    window = start(qtbot, folder)
    window.navigation.disk_action.trigger()
    menu = window.navigation.disk_menu
    assert menu is not None and menu.isVisible()
    texts = [a.text() for a in menu.actions()]
    assert texts[:2] == [str(Path.home()), "/"]
    wait(qtbot, window, menu.actions()[1].trigger)
    assert window.cwd == "/"
    menu.close()


def test_mounted_volumes() -> None:
    lines = [
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw",
        "2 1 0:5 / /proc rw - proc proc rw",
        "3 1 0:6 / /run rw - tmpfs tmpfs rw",
        "4 1 8:2 / /run/media/u/My\\040Disk\\134x rw shared:1 - vfat /dev/sdb1 rw",
        "5 1 8:3 / /boot rw - ext4 /dev/sda2 rw",
        "6 1 0:7 / /mnt/share rw - nfs4 host:/x rw",
        "7 1 0:8 / /var/lib/containers/x rw - overlay overlay rw",
        "8 1 7:0 / /snap/core/1 ro - squashfs /dev/loop0 ro",
        "9 1 8:4 / /data rw - xfs /dev/sdc1 rw",
        "10 1 0:9 / /run/user/1000/gvfs rw - fuse.gvfsd-fuse gvfsd-fuse rw",
        "broken",
    ]
    assert mounted_volumes("\n".join(lines)) == ["/data", "/mnt/share", "/run/media/u/My Disk\\x"]


def test_address_list(qtbot, folder) -> None:  # type: ignore[no-untyped-def]
    odd = str(folder / "od\udcffd")
    old = [f"/old/{n}" for n in range(ADDRESSES - 2)] + [odd, str(folder)]
    SettingsStore().save({"addresses": old})
    window = start(qtbot, folder)
    wait(qtbot, window, lambda: window.open_path(folder / "a.rar", inner="sub"))
    wait(qtbot, window, lambda: window.open_path(folder / "docs"))
    wanted = [str(folder / "docs"), str(folder / "a.rar"), str(folder), *old[: ADDRESSES - 3]]
    assert window.navigation.addresses() == wanted
    window.close()
    assert SettingsStore().load()["addresses"] == wanted

    window = start(qtbot, folder / "music")
    popup = window.navigation.address_list
    window.navigation.show_addresses()
    assert popup.isVisible() and popup.count() == ADDRESSES
    qtbot.keyClick(popup, Qt.Key.Key_Escape)
    assert popup.isHidden() and window.cwd == str(folder / "music")
    window.navigation.show_addresses()
    popup.setCurrentRow(1)
    wait(qtbot, window, lambda: qtbot.keyClick(popup, Qt.Key.Key_Return))
    assert popup.isHidden() and window.cwd == str(folder / "docs")


def test_unsound_addresses_are_not_kept(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "s.json")
    for value in (["a"], ["/a\0"], ["/" + "a" * ADDRESS_LENGTH], ["/a"] * (ADDRESSES + 1), "/a"):
        store.save({"addresses": value})
        assert store.load()["addresses"] == []
    store.save({"addresses": ["/a"]})
    assert store.load()["addresses"] == ["/a"]
