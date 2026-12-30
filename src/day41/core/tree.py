"""Turns a flat listing into folders. No Qt imports here.

Paths are untrusted. The folder structure is for display only; every node keeps
the stored ``ArchiveEntry`` untouched, and that stored path is what later
operations must use. ``..`` and ``.`` are shown literally, never resolved.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from day41.core.models import ArchiveEntry


class Node:
    """A file or folder. ``entry`` is None for a folder the listing never stored."""

    __slots__ = ("_files", "_folders", "children", "entry", "name", "packed", "parent", "size")

    def __init__(self, name: str, parent: Folder | None, entry: ArchiveEntry | None = None) -> None:
        self.name = name
        self.parent = parent
        self.entry = entry
        self.size = entry.size if entry else 0
        self.packed: int | None = entry.packed_size if entry else None

    @property
    def is_dir(self) -> bool:
        return False

    @property
    def path(self) -> str:
        """Display path inside the archive, "/"-separated."""
        parts: list[str] = []
        node: Node = self
        while node.parent is not None:
            parts.append(node.name)
            node = node.parent
        return "/".join(reversed(parts))


class Folder(Node):
    __slots__ = ()

    children: list[Node]
    _folders: dict[str, Folder]

    def __init__(self, name: str, parent: Folder | None, entry: ArchiveEntry | None = None) -> None:
        super().__init__(name, parent, entry)
        self.size = 0
        self.packed = None
        self.children = []
        self._folders = {}

    @property
    def is_dir(self) -> bool:
        return True

    def packed_add(self, amount: int | None) -> None:
        if amount is not None:
            self.packed = (self.packed or 0) + amount

    def subfolder(self, name: str) -> Folder | None:
        return self._folders.get(name)


def _components(path: str) -> list[str]:
    # Empty components cover leading, trailing and doubled slashes.
    return [part for part in path.split("/") if part]


class ArchiveTree:
    """Folders built from entries. Duplicates are all kept."""

    def __init__(self, entries: Iterable[ArchiveEntry] = ()) -> None:
        self.root = Folder("", None)
        self.file_count = 0
        self.total_size = 0
        self.total_packed = 0
        folders = [self.root]  # creation order: parents always precede children
        cache: dict[str, Folder] = {"": self.root}

        def child(parent: Folder, name: str) -> Folder:
            found = parent._folders.get(name)
            if found is None:
                found = Folder(name, parent)
                parent._folders[name] = found
                parent.children.append(found)
                folders.append(found)
            return found

        def resolve(raw: str) -> Folder:
            found = cache.get(raw)
            if found is None:
                found = self.root
                for part in _components(raw):
                    found = child(found, part)
                cache[raw] = found
            return found

        for entry in entries:
            path = entry.path.rstrip("/") if entry.path.endswith("/") else entry.path
            head, _, name = path.rpartition("/")
            if not name:  # "", "/", "///": nothing to name it by, still shown
                name = entry.path
            parent = resolve(head)
            if entry.is_dir:
                existing = parent._folders.get(name)
                if existing is None:
                    child(parent, name).entry = entry
                elif existing.entry is None:
                    existing.entry = entry
                else:  # duplicate folder record: a second, empty row
                    duplicate = Folder(name, parent, entry)
                    parent.children.append(duplicate)
                    folders.append(duplicate)
            else:
                parent.children.append(Node(name, parent, entry))
                parent.size += entry.size
                parent.packed_add(entry.packed_size)
                self.file_count += 1
                self.total_size += entry.size
                self.total_packed += entry.packed_size or 0

        for folder in reversed(folders[1:]):
            owner = folder.parent or self.root
            owner.size += folder.size
            owner.packed_add(folder.packed)
        self.folder_count = len(folders) - 1

    def find(self, path: str) -> Folder | None:
        node: Folder | None = self.root
        for part in _components(path):
            if node is not None:
                node = node.subfolder(part)
        return node

    def walk(self) -> Iterator[Node]:
        """Every node except the root, without recursion."""
        stack: list[Folder] = [self.root]
        while stack:
            for node in stack.pop().children:
                yield node
                if isinstance(node, Folder):
                    stack.append(node)
