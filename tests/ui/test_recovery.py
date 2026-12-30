import itertools
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel
from test_commands import Fake, License, done, load, select

from day41.backends.base import Capability
from day41.core.models import ArchiveError, ArchiveListing, ErrorKind
from day41.core.operations import ReconstructReport, RepairReport, RepairResult, Report
from day41.license.api import LicenseState
from day41.ui.add_dialog import AddDialog
from day41.ui.main_window import MainWindow
from day41.ui.recovery import ProtectDialog, ReconstructResultDialog, RepairResultDialog

HOSTILE = "a\u202e<b>\x1b\n.txt"
ESCAPED = "a\\u202e<b>\\u001b\\u000a.txt"


class Recovery(Fake):
    capabilities = (
        Fake.capabilities
        | Capability.REPAIR
        | Capability.RECOVERY_RECORD
        | Capability.RECOVERY_VOLUMES
    )

    def list_archive(self, archive, password=None):  # type: ignore[no-untyped-def]
        if archive.name == "broken.rar":
            raise ArchiveError(ErrorKind.BAD_ARCHIVE)
        if archive.name == "warned.rar":
            return ArchiveListing(archive, "RAR", warnings=["the archive is damaged"])
        return super().list_archive(archive, password)

    def can_open(self, archive):  # type: ignore[no-untyped-def]
        return archive.suffix == ".rar" and archive.name != "header.rar"

    def repair(self, options, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("repair", options))
        self._work(progress, control)
        return RepairReport(result=RepairResult.COMPLETE, intact=["a"])

    def protect(self, archive, percent, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("protect", percent))
        self._work(progress, control)
        return Report()

    def reconstruct(self, volume, password, progress, control):  # type: ignore[no-untyped-def]
        self.calls.append(("reconstruct", volume))
        self._work(progress, control)
        return ReconstructReport(restored=[volume], complete=True)


@pytest.fixture
def window(qtbot, tmp_path):  # type: ignore[no-untyped-def]
    for name in (
        "a.rar",
        "broken.rar",
        "header.rar",
        "warned.rar",
        "v.part2.rar",
        "v.rev",
        "n.txt",
    ):
        (tmp_path / name).write_bytes(b"x" * 1000)
    backend, licence = Recovery(), License(LicenseState(False, day=1))
    win = MainWindow(backend, opener=lambda _: None, license_service=licence)
    win.backend, win.licence = backend, licence
    qtbot.addWidget(win)
    win.show()
    load(qtbot, win, tmp_path)
    yield win
    backend.go.set()
    win.jobs.cancel()
    win.wait_for_jobs(5)


def enabled(win) -> tuple[bool, bool, bool]:  # type: ignore[no-untyped-def]
    actions = (win.repair_action, win.protect_action, win.reconstruct_action)
    return tuple(a.isEnabled() for a in actions)  # type: ignore[return-value]


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        ((), (False, False, False)),
        (("n.txt",), (False, False, False)),
        (("header.rar",), (True, True, False)),
        (("v.part2.rar",), (True, True, True)),
        (("v.rev",), (False, False, True)),
        (("a.rar", "broken.rar"), (False, False, False)),
    ],
)
def test_enablement(window, names, expected) -> None:  # type: ignore[no-untyped-def]
    select(window, *names)
    assert enabled(window) == expected
    window.backend.capabilities = Capability.LIST
    window._update_commands()
    assert not window.repair_action.isVisible() and not window.repair_separator.isVisible()


@pytest.mark.parametrize("name", ["broken.rar", "header.rar", "warned.rar"])
def test_offer_after_failed_open(qtbot, window, tmp_path, name) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, tmp_path / name)
    assert window.repair_button.isVisible()
    window.repair_button.click()
    qtbot.waitUntil(lambda: window.repair_dialog is not None, timeout=5000)
    assert window.repair_dialog.destination() == tmp_path
    window.repair_dialog.accept()
    qtbot.waitUntil(lambda: window.result_dialog is not None, timeout=5000)
    options = window.backend.calls[0][1]
    assert (options.archive, options.destination) == (tmp_path / name, tmp_path)
    assert window.result_dialog.sentence.text() == "Everything was saved"


def test_offer_survives_first_open(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "broken.rar").write_bytes(b"x")
    win = MainWindow(Recovery())
    qtbot.addWidget(win)
    win.show()
    win.open_path(tmp_path / "broken.rar")
    qtbot.waitUntil(lambda: bool(win.cwd), timeout=5000)
    assert win.repair_button.isVisible() and win.repair_action.isEnabled()
    win.wait_for_jobs()


def test_protect_and_reconstruct_jobs(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.backend.go.clear()
    select(window, "a.rar")
    window.protect_action.trigger()
    qtbot.waitUntil(lambda: window.protect_dialog is not None)
    window.protect_dialog.accept()
    assert window.jobs.window.windowTitle() == "Adding recovery record to a.rar"
    window.backend.go.set()
    done(qtbot, window)
    assert window.backend.calls == [("protect", 3)]
    qtbot.waitUntil(lambda: window.model.row_of("v.rev") >= 0)
    window.wait_for_jobs()
    qtbot.wait(50)
    select(window, "v.rev")
    window.reconstruct_action.trigger()
    qtbot.waitUntil(lambda: window.result_dialog is not None, timeout=5000)
    assert window.result_dialog.sentence.text() == "The volume set is complete"


@pytest.mark.parametrize(
    ("result", "damaged", "lost", "sentence"),
    [
        (RepairResult.COMPLETE, [], [], "Everything was saved"),
        (RepairResult.PARTIAL, [HOSTILE], [HOSTILE], "1 of 3 files were saved"),
        (RepairResult.PARTIAL, [], [], "Some files were saved, but others may be missing"),
        (RepairResult.NOTHING, [], [HOSTILE], "Nothing could be saved"),
    ],
)
def test_repair_results(qtbot, result, damaged, lost, sentence) -> None:  # type: ignore[no-untyped-def]
    shown: list[Path] = []
    output = None if result is RepairResult.NOTHING else Path("/d", HOSTILE)
    report = RepairReport(
        result=result,
        output=output,
        intact=["ok"],
        damaged=damaged,
        lost=lost,
        problems=[HOSTILE],
    )
    dialog = RepairResultDialog(report, shown.append, shown.append)
    qtbot.addWidget(dialog)
    assert dialog.sentence.text() == sentence
    for model in dialog.lists:
        assert model.stringList() == [ESCAPED]
    assert ESCAPED in dialog.details.toPlainText() and dialog.details.isHidden()
    texts = " ".join(w.text() for w in dialog.findChildren(QLabel))
    if result is not RepairResult.COMPLETE:
        assert "repaired" not in (texts + dialog.windowTitle()).lower()
    if output is None:
        assert dialog.path is None
    else:
        assert dialog.path.text() == "/d/" + ESCAPED
        dialog.show_button.click()
        dialog.open_button.click()
        assert shown == [Path("/d"), output]


@pytest.mark.parametrize("complete", [True, False])
def test_reconstruct_results(qtbot, complete) -> None:  # type: ignore[no-untyped-def]
    report = ReconstructReport(
        restored=[Path(HOSTILE)], set_aside=[Path(HOSTILE + ".bad")], complete=complete
    )
    dialog = ReconstructResultDialog(report)
    qtbot.addWidget(dialog)
    assert ("still" in dialog.sentence.text()) is not complete
    assert [m.stringList() for m in dialog.lists] == [[ESCAPED], [ESCAPED + ".bad"]]


def test_many_damaged_entries(qtbot) -> None:  # type: ignore[no-untyped-def]
    report = RepairReport(result=RepairResult.PARTIAL, damaged=[f"file{i}" for i in range(20_000)])
    ticks = [time.perf_counter()]
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start(5)
    dialog = RepairResultDialog(report, print, print)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.wait(100)
    timer.stop()
    assert dialog.lists[0].rowCount() == 20_000
    assert max(b - a for a, b in itertools.pairwise(ticks)) < 0.5


def test_protect_limits_and_recovery_volumes(qtbot, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dialog = ProtectDialog(tmp_path / "a.rar")
    qtbot.addWidget(dialog)
    assert (dialog.percent.minimum(), dialog.percent.value(), dialog.percent.maximum()) == (
        1,
        3,
        1000,
    )
    dialog.set_size(OSError())
    assert not dialog.extra.text()
    dialog.set_size(10_000_000)
    assert "approximately" in dialog.extra.text()
    add = AddDialog(tmp_path / "n.rar", [], str(tmp_path))
    qtbot.addWidget(add)
    assert not add.recovery_volumes.isEnabled()
    add.volume.setText("5")
    add.recovery_volumes.setValue(2)
    assert add.options().recovery_volumes == 2
    add.volume.clear()
    assert add.options().recovery_volumes is None


def test_day_41_asks_for_key_but_not_to_test(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.licence.now = LicenseState(False, day=41)
    for name, action in (
        ("a.rar", window.repair_action),
        ("a.rar", window.protect_action),
        ("v.part2.rar", window.reconstruct_action),
    ):
        window.message = None
        select(window, name)
        action.trigger()
        qtbot.waitUntil(lambda: window.message is not None, timeout=5000)
        assert "key" in window.message.text()
        window.message.reject()
    assert window.repair_dialog is None and window.protect_dialog is None
    assert not window.backend.calls
    window.message = None
    select(window, "a.rar")
    window.test_action.trigger()
    done(qtbot, window)
    assert window.backend.calls[0][0] == "test"
