from pathlib import Path

import pytest

from day41.backends.rar import engine as engine_module
from day41.backends.rar.backend import RarBackend, error_kind, reconcile
from day41.backends.rar.libarchive_names import NamedEntry, read_names
from day41.backends.rar.listing import ListingParser
from day41.core.models import ArchiveEntry, ArchiveError, ErrorKind


def field(label: str, value: str) -> str:
    return f"{label:>12}: {value}\n"


HEADER = "\nArchive: /x.rar\nDetails: RAR 5, volume 1, solid, recovery record, lock\n\n"
FILE = (
    field("Name", "a \u2028b ")
    + field("Type", "File")
    + field("Size", "12")
    + field("Packed size", "9")
    + field("mtime", "2026-01-02 03:04:05,000000006")
    + field("CRC32 MAC", "DEADBEEF")
    + field("Flags", "encrypted ")
    + "\n"
)
SERVICE = field("Name", "QO") + field("Type", "Service") + "\n"


def parse(text: str, step: int = 7):
    parser = ListingParser()
    for start in range(0, len(text), step):
        parser.feed(text[start : start + step])
    return parser.finish()


def test_parser_fields_any_chunking() -> None:
    result = parse(HEADER + FILE + SERVICE)
    assert result.warnings == []
    assert result.solid and result.locked and result.recovery_record and result.volume
    assert not result.headers_encrypted
    assert result.entries == [
        ArchiveEntry(
            path="a \u2028b ",
            size=12,
            packed_size=9,
            mtime_ns=1767323045_000000006,
            crc="DEADBEEF",
            encrypted=True,
        )
    ]


@pytest.mark.parametrize(
    "bad",
    [
        field("Name", "a") + field("Type", "File") + field("Type", "File") + "\n",
        field("Name", "a") + "stray\n" + field("Type", "File") + "\n",
        field("Name", "") + field("Type", "File") + "\n",
        field("Name", "a") + "\n",
        field("Name", "a") + field("Type", "File") + field("Size", "-1") + "\n",
        field("Type", "File") + "\n",
    ],
)
def test_parser_reports_anomalies(bad: str) -> None:
    assert parse(HEADER + bad).warnings


def test_parser_unknown_field_is_flagged_not_warned() -> None:
    result = parse(HEADER + field("Name", "a") + field("Type", "File") + field("Owner", "x"))
    assert result.unknown_fields and not result.warnings


def test_parser_without_header() -> None:
    assert not parse("\nx.rar is not RAR archive\n").header_found


def test_reconcile() -> None:
    entries = [ArchiveEntry(path="n", size=1)]
    real = [NamedEntry("n\nm", False, 1, None)]
    assert reconcile(entries, real) == [ArchiveEntry(path="n\nm", size=1)]
    assert reconcile(entries, [NamedEntry("other", False, 1, None)]) is None
    assert reconcile(entries, [NamedEntry("n\nm", False, 2, None)]) is None
    assert reconcile(entries, []) is None


@pytest.mark.parametrize(
    ("code", "stderr", "password", "kind"),
    [
        (11, "", True, ErrorKind.WRONG_PASSWORD),
        (11, "", False, ErrorKind.PASSWORD_REQUIRED),
        (12, "Read error in the file stdin", True, ErrorKind.WRONG_PASSWORD),
        (12, "Read error in the file /x.rar", True, ErrorKind.READ),
        (12, "Read error in the file stdin", False, ErrorKind.READ),
        (1, "", False, ErrorKind.WARNING),
        (15, "", False, ErrorKind.LIMIT),
        (255, "", False, ErrorKind.CANCELLED),
        (99, "", False, ErrorKind.UNKNOWN),
    ],
)
def test_error_kind(code: int, stderr: str, password: bool, kind: ErrorKind) -> None:
    assert error_kind(code, stderr, password) is kind


@pytest.mark.parametrize("password", ["a\nb", "a\0b", "x" * 128, "a\udcff"])
def test_bad_password_rejected_before_engine(password: str, tmp_path: Path) -> None:
    class NoEngine(RarBackend):
        @property
        def engine(self):
            raise AssertionError("engine was needed")

    with pytest.raises(ArchiveError) as caught:
        NoEngine().list_archive(tmp_path / "x.rar", password)
    assert caught.value.kind is ErrorKind.USAGE
    assert password not in str(caught.value)


def test_can_open(tmp_path: Path) -> None:
    backend = RarBackend()
    cases = {
        "rar4": (b"Rar!\x1a\x07\x00", True),
        "rar5": (b"Rar!\x1a\x07\x01\x00", True),
        "sfx": (b"\x7fELF" + b"\0" * 1_200_000 + b"Rar!\x1a\x07\x01\x00", True),
        "text": (b"about Rar!\x1a\x07\x01\x00", False),
        "empty": (b"", False),
    }
    for name, (data, expected) in cases.items():
        (tmp_path / name).write_bytes(data)
        assert backend.can_open(tmp_path / name) is expected, name
    assert backend.can_open(tmp_path) is False
    assert backend.can_open(tmp_path / "missing") is False


def fake(path: Path, version: str) -> Path:
    path.write_text(f"#!/bin/sh\necho {version}\n")
    path.chmod(0o755)
    return path


def test_locate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DAY41_RAR", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(engine_module, "_FALLBACK_DIRS", ())
    with pytest.raises(ArchiveError) as caught:
        engine_module.locate()
    assert caught.value.kind is ErrorKind.ENGINE_MISSING
    fake(tmp_path / "unrar", "7.29")
    found = engine_module.locate()
    assert found.version == (7, 29) and found.outdated and not found.can_write
    fake(tmp_path / "rar", "7.30")
    found = engine_module.locate()
    assert found.path == tmp_path / "rar" and found.can_write and not found.outdated
    monkeypatch.setenv("DAY41_RAR", str(tmp_path / "gone"))
    with pytest.raises(ArchiveError):
        engine_module.locate()
    assert engine_module.locate(tmp_path / "unrar").version == (7, 29)


def test_libarchive_unsupported(tmp_path: Path) -> None:
    (tmp_path / "junk").write_bytes(b"junk")
    assert read_names(tmp_path / "junk") is None
