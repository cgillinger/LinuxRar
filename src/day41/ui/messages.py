"""Plain sentences for errors and listing warnings."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QCoreApplication

from day41.core.models import ErrorKind

PASSWORD_KINDS = (ErrorKind.PASSWORD_REQUIRED, ErrorKind.WRONG_PASSWORD)


def _tr(text: str) -> str:
    return QCoreApplication.translate("messages", text)


def error_text(kind: ErrorKind) -> str:
    texts = {
        ErrorKind.WARNING: "The engine reported a warning.",
        ErrorKind.FATAL: "The engine could not finish the job.",
        ErrorKind.CHECKSUM: "A checksum did not match. The archive is damaged.",
        ErrorKind.LOCKED: "The archive is locked and cannot be changed.",
        ErrorKind.WRITE: "Writing failed. Check free space and permissions.",
        ErrorKind.OPEN: "The file could not be opened.",
        ErrorKind.USAGE: "The engine did not accept these settings.",
        ErrorKind.WILDCARD: (
            "RAR reads * and ? in names as “any characters”, so it could have taken other "
            "files too. Nothing was changed. Use a name without * and ?."
        ),
        ErrorKind.ENCODING: (
            "A file name contains characters that cannot be stored. Rename the file shown "
            "under details, or leave it out, and try again."
        ),
        ErrorKind.MEMORY: "There was not enough memory.",
        ErrorKind.CREATE: "A file or folder could not be created.",
        ErrorKind.NO_FILES: "No matching files were found.",
        ErrorKind.FILTERED_OUT: "No files matched the time filter.",
        ErrorKind.WRONG_PASSWORD: "The password is wrong.",
        ErrorKind.PASSWORD_REQUIRED: "A password is needed.",
        ErrorKind.READ: "The file could not be read.",
        ErrorKind.BAD_ARCHIVE: "The file is damaged or is not a supported archive.",
        ErrorKind.DELETE: "A file could not be deleted.",
        ErrorKind.LIMIT: "The archive exceeds a safety limit.",
        ErrorKind.CANCELLED: "The operation was cancelled.",
        ErrorKind.ENGINE_MISSING: (
            "The rar engine was not found: Day 41 needs RARLAB's rar program. Download “RAR "
            "for Linux” from https://www.rarlab.com/download.htm, unpack it, and copy the "
            "files rar and unrar to /usr/local/bin or to .local/bin in your home folder. Then "
            "start Day 41 again."
        ),
        ErrorKind.TOOL_MISSING: (
            "This format needs a program that is missing: install the package 7zip (7z) or "
            "libarchive from your distribution."
        ),
        ErrorKind.UNKNOWN: "Something unexpected went wrong.",
    }
    return _tr(texts[kind])


def plain_warnings(warnings: Sequence[str]) -> list[str]:
    """Each distinct plain sentence once; the technical text is shown separately."""
    known = (
        (
            "damaged",
            "This archive is damaged. Some files may be missing from the list.",
        ),
        (
            "listings disagree",
            "Some file names may not be what they seem. Be careful when extracting.",
        ),
        ("control characters", "Some file names contain unusual characters, shown as codes."),
        ("size unknown", "The size of the file inside is only known once it is extracted."),
        (
            "second reader",
            "Two ways of reading this archive gave different results. Be careful when extracting.",
        ),
    )
    other = "Parts of this archive's file list could not be understood."
    found = [next((plain for key, plain in known if key in w), other) for w in warnings]
    return [_tr(text) for text in dict.fromkeys(found)]
