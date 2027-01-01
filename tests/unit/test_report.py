"""Reports: columns, totals and hostile names."""

from html.parser import HTMLParser

from day41.core import report
from day41.core.models import ArchiveEntry
from day41.core.tree import ArchiveTree

HOSTILE = 'a<script>alert("x")</script>\u202etxt\n.exe'
ENTRIES = [
    ArchiveEntry("docs", is_dir=True),
    ArchiveEntry("docs/a.txt", size=5, packed_size=3, crc="AABBCCDD"),
    ArchiveEntry("b.bin", size=12345, packed_size=100),
]


def made(entries=ENTRIES, choice=None, path="/x/a.rar"):  # type: ignore[no-untyped-def]
    return report.tables([report.Source(path, entries)], choice or report.Choice(), report.Labels())


def test_text_columns_are_fixed_sizes_right_aligned_and_totalled() -> None:
    lines = report.render_text("Report", made()).splitlines()
    assert "Archive: /x/a.rar" in lines
    head = next(line for line in lines if line.startswith(" Size"))
    assert head.split() == ["Size", "Packed", "Modified", "Checksum", "Name"]
    small = next(line for line in lines if line.endswith("docs/a.txt"))
    big = next(line for line in lines if line.endswith("b.bin"))
    assert small.startswith("    5       3") and big.startswith("12345     100")
    assert small.index("docs/a.txt") == big.index("b.bin") == head.index("Name")
    assert lines[-1] == "Total: 2 files, 1 folders, 12350 bytes, 103 bytes packed"


def test_only_what_was_chosen() -> None:
    choice = report.Choice(archive=False, sizes=False, packed=False, dates=False)
    text = report.render_text("Report", made(choice=choice))
    assert "/x/a.rar" not in text and "12345" not in text and "AABBCCDD" in text


def test_hostile_names_are_escaped_in_both_formats() -> None:
    parts = made([ArchiveEntry(HOSTILE, attributes="<b>\x1b")], path="/<i>\udcff.rar")
    text = report.render_text("Report", parts)
    text.encode("utf-8")
    assert "\u202e" not in text and "\\u202etxt\\u000a.exe" in text and "\x1b" not in text
    page = report.render_html('<script>"t"', parts)
    page.encode("utf-8")
    assert "<script" not in page and "<b>" not in page and "<i>" not in page
    assert "\u202e" not in page and "\\u202e" in page and "&quot;x&quot;" in page
    assert '<meta charset="utf-8">' in page and "<title>&lt;script&gt;&quot;t&quot;</title>" in page
    tags: list[str] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):  # type: ignore[no-untyped-def]
            tags.append(tag)

    Tags().feed(page)
    assert set(tags) <= {"html", "head", "meta", "title", "style", "body", "h1", "h2", "p",
                         "table", "tr", "th", "td"}  # fmt: skip


def test_an_empty_listing_and_one_that_failed() -> None:
    text = report.render_text("Report", made([]))
    assert "Name" in text and "Total: 0 files, 0 folders, 0 bytes" in text
    failed = report.tables(
        [report.Source("/x/b.rar", error="needs a password")], report.Choice(), report.Labels()
    )
    assert "needs a password" in report.render_text("Report", failed)
    assert "<table" not in report.render_html("Report", failed)


def test_a_time_out_of_range_is_not_an_error() -> None:
    assert report.format_date(10**30) == "?" and report.format_date(None) == ""


def test_selected_only_brings_what_is_below_a_folder_once() -> None:
    entries = [
        ArchiveEntry("unstored/a"),
        ArchiveEntry("stored", is_dir=True),
        ArchiveEntry("stored/b"),
        ArchiveEntry("storedx"),
    ]
    tree = ArchiveTree(entries)
    nodes = {node.path: node for node in tree.walk()}

    def chosen(*paths: str) -> list[str]:
        return [e.path for e in report.selected_entries([nodes[p] for p in paths])]

    assert chosen("unstored") == ["unstored/a"]
    assert chosen("stored") == ["stored", "stored/b"]
    assert chosen("stored/b", "stored") == ["stored/b", "stored"]
