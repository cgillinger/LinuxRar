"""Measure the real MainWindow with 200,000 entries. Backend time is excluded.

Run: python benchmarks/large_list.py [entries]
"""

from __future__ import annotations

import os
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

from day41.backends.base import Capability
from day41.core.models import ArchiveEntry, ArchiveListing
from day41.core.tree import ArchiveTree
from day41.ui.main_window import MainWindow

REPEATS = 3
SCROLLS = 100
SHAPES = ("flat", "nested")


def make_entries(count: int, shape: str) -> list[ArchiveEntry]:
    entries = []
    for i in range(count):
        # Multiplicative hash: unsorted, repeatable input.
        h = (i * 2654435761) % 2**32
        name = f"File_{h:08x}_{i}.dat"
        if shape == "nested":
            name = f"top{i % 2000 % 40:02d}/sub{i % 2000:04d}/{name}"
        entries.append(
            ArchiveEntry(
                name,
                size=h % 10**8,
                packed_size=h % 10**7,
                mtime_ns=(1_600_000_000 + h % 10**8) * 10**9,
                crc=f"{h:08X}",
                attributes="-rw-r--r--",
            )
        )
    return entries


class Fake:
    capabilities = Capability.LIST

    def __init__(self, entries: list[ArchiveEntry]) -> None:
        self.entries = entries

    def can_open(self, archive: Path) -> bool:
        return True

    def list_archive(self, archive: Path, password: str | None = None) -> ArchiveListing:
        return ArchiveListing(archive, "RAR", self.entries)


class PaintSpy(QObject):
    """Records the first viewport paint that happens with rows in the model."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window = window
        self.painted: tuple[float, float] | None = None
        window.view.viewport().installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Paint
            and self.painted is None
            and self.window.in_archive
            and self.window.model.rowCount() > 1
        ):
            # Zero timer: runs after this paint has been carried out.
            self.painted = (0.0, 0.0)
            QTimer.singleShot(0, self.stamp)
        return False

    def stamp(self) -> None:
        self.painted = (time.perf_counter(), time.process_time())


Samples = dict[str, list[tuple[float, float]]]


def timed(samples: Samples, label: str, action: Callable[[], object]) -> None:
    wall, cpu = time.perf_counter(), time.process_time()
    action()
    samples.setdefault(label, []).append((time.perf_counter() - wall, time.process_time() - cpu))


def memory(field: str) -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(field):
            return int(line.split()[1]) / 1024
    return 0.0


def child(count: int, shape: str) -> None:
    app = QApplication([])
    entries = make_entries(count, shape)
    base_rss = memory("VmRSS")
    samples: Samples = {}
    stalls: list[float] = []

    for _ in range(REPEATS):
        tree: list[ArchiveTree] = []
        timed(samples, "build tree", lambda t=tree: t.append(ArchiveTree(entries)))
        folders = tree[0].folder_count
        tree.clear()

    folder = tempfile.TemporaryDirectory()
    archive = Path(folder.name, "bench.rar")
    archive.touch()
    window = None
    for _ in range(REPEATS):
        if window is not None:
            window.close()
            window.deleteLater()
        window = MainWindow(Fake(entries), start_folder=folder.name)
        window.wait_for_jobs()
        window.show()
        app.processEvents()
        spy = PaintSpy(window)
        gaps = [0.0]
        last = [time.perf_counter()]

        def tick(gaps: list[float] = gaps, last: list[float] = last) -> None:
            now = time.perf_counter()
            gaps[0] = max(gaps[0], now - last[0])
            last[0] = now

        timer = QTimer()
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.timeout.connect(tick)
        timer.start(5)
        wall, cpu = time.perf_counter(), time.process_time()
        last[0] = wall
        window.open_path(archive)
        while spy.painted is None or spy.painted[0] == 0.0:
            app.processEvents(QEventLoop.ProcessEventsFlag.WaitForMoreEvents)
            if time.perf_counter() - wall > 60:
                raise RuntimeError("no paint within 60 s")
        tick()
        timer.stop()
        samples.setdefault("open to first paint", []).append(
            (spy.painted[0] - wall, spy.painted[1] - cpu)
        )
        stalls.append(gaps[0])
    assert window is not None
    viewport = window.view.viewport()

    def sort(column: int, order: Qt.SortOrder) -> None:
        window.view.sortByColumn(column, order)
        viewport.repaint()

    for _ in range(REPEATS):
        for column, label in enumerate(("name", "size", "packed", "type", "modified", "crc")):
            # Reset to another column so each measurement sorts real disorder.
            sort((column + 1) % 6 if column != 5 else 1, Qt.SortOrder.AscendingOrder)
            timed(samples, f"sort {label}", lambda c=column: sort(c, Qt.SortOrder.DescendingOrder))
    sort(0, Qt.SortOrder.AscendingOrder)

    bar = window.view.verticalScrollBar()

    def scroll(position: int) -> None:
        bar.setValue(position)
        viewport.repaint()

    for i in range(SCROLLS):
        position = (i * 7919) % (bar.maximum() + 1)
        timed(samples, "scroll repaint", lambda p=position: scroll(p))
    rows = window.model.rowCount()

    def search(text: str) -> None:
        window.search.setText(text)
        window.run_search()  # skips the fixed 200 ms debounce
        viewport.repaint()

    hits = {}
    for label, needle in (("broad", "file_"), ("narrow", "_1234.")):
        for _ in range(REPEATS):
            search("")
            timed(samples, f"search {label}", lambda n=needle: search(n))
        hits[label] = window.model.rowCount()

    print(f"\n[{shape}] {count} entries, {folders} folders, {rows} rows in the shown folder")
    print(f"  search hits: broad {hits['broad']}, narrow {hits['narrow']}")
    print(f"  {'measure':<22}{'n':>4}{'median ms':>11}{'worst ms':>10}{'cpu med ms':>12}")

    def row(label: str, walls: list[float], cpus: list[float] | None = None) -> None:
        cpu = f"{statistics.median(cpus) * 1000:12.1f}" if cpus else ""
        print(
            f"  {label:<22}{len(walls):>4}{statistics.median(walls) * 1000:11.1f}"
            f"{max(walls) * 1000:10.1f}{cpu}"
        )

    for label, values in samples.items():
        row(label, [v[0] for v in values], [v[1] for v in values])
    row("max loop stall (load)", stalls)
    print(
        f"  RSS MiB: entries only {base_rss:.0f}, now {memory('VmRSS'):.0f}, "
        f"peak {memory('VmHWM'):.0f}"
    )
    window.close()


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["--child"]:
        child(int(args[1]), args[2])
        return
    count = int(args[0]) if args else 200_000
    app = QApplication([])
    gil = getattr(sys, "_is_gil_enabled", lambda: True)()
    print(
        f"platform {app.platformName()}, python {sys.version.split()[0]}, GIL {gil}, "
        f"load {os.getloadavg()[0]:.1f}/{os.cpu_count()} cpus, {REPEATS} repetitions",
        flush=True,
    )
    for shape in SHAPES:
        # Own process per shape, so memory figures do not carry over.
        subprocess.run([sys.executable, __file__, "--child", str(count), shape], check=True)
    print(f"\nload at end {os.getloadavg()[0]:.1f}")


if __name__ == "__main__":
    main()
