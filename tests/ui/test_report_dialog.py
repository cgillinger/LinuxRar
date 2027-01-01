"""Tools → Generate report and File → Print."""

from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QDialog
from test_window import Fake, load, wait

from day41.ui import report
from day41.ui.main_window import MainWindow


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name in ("a.rar", "locked.rar", "crash.rar"):
        (tmp_path / name).write_bytes(b"x")
    return tmp_path


@pytest.fixture
def window(qtbot, folder):  # type: ignore[no-untyped-def]
    made = MainWindow(Fake())
    qtbot.addWidget(made)
    made.show()
    wait(qtbot, made, lambda: made.open_path(folder))
    yield made
    made.wait_for_jobs(5)


def opened(window: MainWindow) -> report.ReportDialog:
    window.report_action.trigger()
    dialog = window.findChild(report.ReportDialog)
    assert dialog is not None
    return dialog


def save(qtbot, dialog: report.ReportDialog, path: Path) -> str:  # type: ignore[no-untyped-def]
    dialog.save_button.click()
    assert dialog.file_dialog is not None
    dialog.file_dialog.selectFile(str(path))
    dialog.file_dialog.accept()
    qtbot.waitUntil(path.exists, timeout=5000)
    return path.read_text(encoding="utf-8")


def select(window: MainWindow, *names: str) -> None:
    window.view.clearSelection()
    for name in names:
        window.view.selectRow(window.model.row_of(name))


def test_the_open_archive_is_saved_with_the_chosen_content(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    load(qtbot, window, "a.rar")
    select(window, "sub")
    dialog = opened(window)
    text = save(qtbot, dialog, folder / "all.txt")
    assert "zeta.txt" in text and "sub/inner/needle.txt" in text and "evil\\u202etxt.exe" in text
    dialog.selected_only.setChecked(True)
    dialog.include["sizes"].setChecked(False)
    dialog.as_html.setChecked(True)
    page = save(qtbot, dialog, folder / "some.html")
    assert "sub/inner/needle.txt" in page and "zeta" not in page and ">Size<" not in page


def test_selected_archives_on_disk_are_listed_without_asking(qtbot, window, folder) -> None:  # type: ignore[no-untyped-def]
    select(window, "a.rar")
    window.view.selectionModel().select(
        window.model.index(window.model.row_of("locked.rar"), 0),
        window.view.selectionModel().SelectionFlag.Select
        | window.view.selectionModel().SelectionFlag.Rows,
    )
    dialog = opened(window)
    assert not dialog.selected_only.isEnabled()
    text = save(qtbot, dialog, folder / "disk.txt")
    assert "Alpha.txt" in text and "locked.rar" in text and "needs a password" in text


def test_nothing_to_report_on_is_told(window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    told: list[str] = []
    monkeypatch.setattr(window, "_tell", lambda title, text: told.append(text))
    window.view.clearSelection()
    window.report_action.trigger()
    assert told and window.findChild(report.ReportDialog) is None


def test_show_opens_the_viewer_or_the_browser(qtbot, window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    urls: list[QUrl] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url) or True)
    load(qtbot, window, "a.rar")
    dialog = opened(window)
    dialog.show_button.click()
    assert dialog.viewer is not None and "Alpha.txt" in dialog.viewer.text.toPlainText()
    dialog.viewer.reject()
    dialog.as_html.setChecked(True)
    dialog.show_button.click()
    assert Path(urls[0].toLocalFile()).read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


@pytest.mark.parametrize(("selection", "shown"), [((), True), (("Alpha.txt",), False)])
def test_print_builds_a_document_of_the_list(  # type: ignore[no-untyped-def]
    qtbot, window, folder, monkeypatch, selection, shown
) -> None:
    pdf = folder / "list.pdf"
    asked: list[QPrinter] = []
    documents = []

    class Dialog(QDialog):
        def __init__(self, printer: QPrinter, parent: MainWindow) -> None:
            super().__init__(parent)
            # Never the real default printer.
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(pdf))
            asked.append(printer)

        def show(self) -> None:
            self.accept()

    class Document(report.QTextDocument):
        def setHtml(self, html: str) -> None:
            documents.append(html)
            super().setHtml(html)

    monkeypatch.setattr(report, "QPrintDialog", Dialog)
    monkeypatch.setattr(report, "QTextDocument", Document)
    load(qtbot, window, "a.rar")
    window.view.clearSelection()
    if selection:
        select(window, *selection)
    window.view.horizontalHeader().moveSection(1, 0)
    window.print_action.trigger()
    assert asked and pdf.stat().st_size > 0
    (page,) = documents
    assert "Alpha.txt" in page and ("zeta.txt" in page) is shown
    assert page.index(">Size<") < page.index(">Name<")
    # The archive really stores a folder named ".."; the row that goes up is not printed.
    assert page.count(">..<") == int(shown)


def test_a_disk_folder_prints_only_the_columns_it_shows(window, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    documents: list[str] = []

    class Dialog(QDialog):
        def __init__(self, printer: QPrinter, parent: MainWindow) -> None:
            super().__init__(parent)

        def show(self) -> None:
            self.reject()  # nothing is printed

    class Document(report.QTextDocument):
        def setHtml(self, html: str) -> None:
            documents.append(html)

    monkeypatch.setattr(report, "QPrintDialog", Dialog)
    monkeypatch.setattr(report, "QTextDocument", Document)
    window.view.clearSelection()
    window.print_action.trigger()
    (page,) = documents
    assert ">a.rar<" in page and ">Name<" in page and ">..<" not in page
    assert ">Packed<" not in page and ">Checksum<" not in page
