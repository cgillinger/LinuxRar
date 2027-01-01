"""Reports about archives, as plain text or one self-contained HTML file. No Qt here.

Every string in a report, names and paths above all, is untrusted: both renderers
make control and bidi characters visible, and the HTML one escapes all markup.
"""

from __future__ import annotations

import html
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from day41.core.models import ArchiveEntry
from day41.core.text import escape_text
from day41.core.tree import Folder, Node


@dataclass(frozen=True, slots=True)
class Choice:
    """What a report includes."""

    archive: bool = True  # the archive's name and path
    names: bool = True
    sizes: bool = True
    packed: bool = True
    dates: bool = True
    checksums: bool = True
    attributes: bool = True


@dataclass(frozen=True, slots=True)
class Labels:
    """The words of a report, in the user's language."""

    archive: str = "Archive: {path}"
    name: str = "Name"
    size: str = "Size"
    packed: str = "Packed"
    modified: str = "Modified"
    checksum: str = "Checksum"
    attributes: str = "Attributes"
    total: str = "Total: {files} files, {folders} folders"
    total_size: str = "{size} bytes"
    total_packed: str = "{size} bytes packed"


@dataclass(frozen=True, slots=True)
class Source:
    """One archive. ``error`` tells why it could not be listed."""

    path: str
    entries: Sequence[ArchiveEntry] = ()
    note: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class Table:
    """Unescaped strings; the renderers escape every one."""

    headers: Sequence[str]
    rows: Sequence[Sequence[str]]
    right: frozenset[int] = frozenset()  # columns aligned to the right
    title: str = ""
    notes: Sequence[str] = ()
    totals: str = ""


def selected_entries(nodes: Sequence[object]) -> list[ArchiveEntry]:
    """The stored entries of these rows; a folder brings everything below it."""
    found: dict[int, ArchiveEntry] = {}
    stack = [n for n in reversed(nodes) if isinstance(n, Node)]
    while stack:
        node = stack.pop()
        if node.entry is not None:
            found[id(node.entry)] = node.entry
        if isinstance(node, Folder):
            stack.extend(reversed(node.children))
    return list(found.values())


def format_date(mtime_ns: int | None) -> str:
    """Local time. A stored time can be anything."""
    if mtime_ns is None:
        return ""
    try:
        moment = time.localtime(mtime_ns // 1_000_000_000)
        return time.strftime("%Y-%m-%d %H:%M", moment)
    except (OverflowError, OSError, ValueError):
        return "?"


def _table(source: Source, choice: Choice, labels: Labels) -> Table:
    title = labels.archive.format(path=source.path) if choice.archive else ""
    if source.error:
        return Table((), (), title=title, notes=(source.error,))
    entries = source.entries
    # The name comes last: its length then moves no other column.
    columns: list[tuple[bool, str, bool, Callable[[ArchiveEntry], str]]] = [
        (choice.sizes, labels.size, True, lambda e: "" if e.is_dir else str(e.size)),
        (
            choice.packed and any(e.packed_size is not None for e in entries),
            labels.packed,
            True,
            lambda e: "" if e.is_dir or e.packed_size is None else str(e.packed_size),
        ),
        (choice.dates, labels.modified, False, lambda e: format_date(e.mtime_ns)),
        (
            choice.checksums and any(e.crc for e in entries),
            labels.checksum,
            False,
            lambda e: e.crc or "",
        ),
        (
            choice.attributes and any(e.attributes for e in entries),
            labels.attributes,
            False,
            lambda e: e.attributes,
        ),
        (
            choice.names,
            labels.name,
            False,
            lambda e: e.path + "/" if e.is_dir and not e.path.endswith("/") else e.path,
        ),
    ]
    used = [column for column in columns if column[0]]
    files = [e for e in entries if not e.is_dir]
    totals = [labels.total.format(files=len(files), folders=len(entries) - len(files))]
    if choice.sizes:
        totals.append(labels.total_size.format(size=sum(e.size for e in files)))
    packed = [e.packed_size for e in files if e.packed_size is not None]
    if choice.packed and packed:
        totals.append(labels.total_packed.format(size=sum(packed)))
    return Table(
        [header for _, header, _, _ in used],
        [[cell(entry) for *_, cell in used] for entry in entries],
        frozenset(number for number, column in enumerate(used) if column[2]),
        title,
        (source.note,) if source.note else (),
        ", ".join(totals),
    )


def tables(sources: Sequence[Source], choice: Choice, labels: Labels) -> list[Table]:
    return [_table(source, choice, labels) for source in sources]


def render_text(title: str, parts: Sequence[Table]) -> str:
    lines = [escape_text(title)]
    for table in parts:
        lines.append("")
        if table.title:
            lines.append(escape_text(table.title))
        lines += [escape_text(note) for note in table.notes]
        if table.headers:
            cells = [[escape_text(c) for c in row] for row in (table.headers, *table.rows)]
            widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
            cells.insert(1, ["-" * width for width in widths])
            for row in cells:
                padded = (
                    cell.rjust(width) if number in table.right else cell.ljust(width)
                    for number, (cell, width) in enumerate(zip(row, widths, strict=True))
                )
                lines.append("  ".join(padded).rstrip())
        if table.totals:
            lines.append(escape_text(table.totals))
    return "\n".join(lines) + "\n"


def _html(text: str) -> str:
    return html.escape(escape_text(text), quote=True)


_STYLE = (
    "body { font-family: sans-serif; } "
    "th { border-bottom: 1px solid #888; } "
    "td { white-space: pre-wrap; vertical-align: top; }"
)


def render_html(title: str, parts: Sequence[Table]) -> str:
    """A whole document: no scripts, nothing fetched from anywhere."""
    out = [
        "<!DOCTYPE html>",
        '<html><head><meta charset="utf-8">',
        f"<title>{_html(title)}</title>",
        f"<style>{_STYLE}</style>",
        "</head><body>",
        f"<h1>{_html(title)}</h1>",
    ]
    for table in parts:
        if table.title:
            out.append(f"<h2>{_html(table.title)}</h2>")
        out += [f"<p>{_html(note)}</p>" for note in table.notes]
        if table.headers:
            sides = ["right" if n in table.right else "left" for n in range(len(table.headers))]
            out.append('<table cellspacing="0" cellpadding="3">')
            heads = zip(table.headers, sides, strict=True)
            out.append(
                "<tr>" + "".join(f'<th align="{s}">{_html(h)}</th>' for h, s in heads) + "</tr>"
            )
            for row in table.rows:
                cells = zip(row, sides, strict=True)
                out.append(
                    "<tr>" + "".join(f'<td align="{s}">{_html(c)}</td>' for c, s in cells) + "</tr>"
                )
            out.append("</table>")
        if table.totals:
            out.append(f"<p>{_html(table.totals)}</p>")
    out.append("</body></html>")
    return "\n".join(out) + "\n"
