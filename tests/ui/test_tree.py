from day41.core.models import ArchiveEntry
from day41.core.tree import ArchiveTree, Folder


def names(folder: Folder) -> list[tuple[str, bool]]:
    return sorted((n.name, n.is_dir) for n in folder.children)


def tree(*paths: str) -> ArchiveTree:
    return ArchiveTree([ArchiveEntry(p, size=1, packed_size=1) for p in paths])


def test_missing_parents_are_synthesized_with_totals() -> None:
    result = tree("a/b/c.txt", "a/d.txt")
    a = result.find("a")
    assert a is not None and a.entry is None
    assert (a.size, a.packed, result.file_count, result.folder_count) == (2, 2, 2, 2)


def test_stored_folder_is_merged_in_either_order() -> None:
    folder = ArchiveEntry("a/", is_dir=True)
    file = ArchiveEntry("a/x")
    for entries in ([folder, file], [file, folder]):
        result = ArchiveTree(entries)
        assert names(result.root) == [("a", True)]
        assert result.find("a").entry is folder  # type: ignore[union-attr]


def test_duplicates_and_file_folder_clash_are_kept() -> None:
    result = tree("a", "a", "a/b")
    assert names(result.root) == [("a", False), ("a", False), ("a", True)]
    dirs = ArchiveTree([ArchiveEntry("d", is_dir=True), ArchiveEntry("d", is_dir=True)])
    assert names(dirs.root) == [("d", True), ("d", True)]


def test_hostile_paths_are_shown_but_never_rewritten() -> None:
    paths = ["/etc/passwd", "../../up", "x//y", "trail/", "", "///", "a/./b"]
    result = tree(*paths)
    stored = sorted(n.entry.path for n in result.walk() if n.entry)
    assert stored == sorted(paths)
    assert result.find("..") is not None
    assert result.find("etc") is not None
    assert result.find("x") is not None


def test_extremely_deep_path_needs_no_recursion() -> None:
    deep = "d/" * 20_000 + "f"
    result = tree(deep)
    assert result.folder_count == 20_000
    assert sum(1 for _ in result.walk()) == 20_001
    assert result.root.size == 1
    assert result.find("d/" * 20_000).children[0].path == deep  # type: ignore[union-attr]
