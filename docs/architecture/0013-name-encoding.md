# ADR 0013: Names that are not stored as Unicode

Status: decided by the architect 2027-01-01; implemented; tested with ZIP; not verified
with a real RAR4 archive.

## Context

RAR5 names are UTF-8 and 7z names UTF-16. Old ZIP files (without the UTF-8 mark), RAR4,
TAR and CPIO can hold names in any code page. `rar` for Linux has no switch for the code
page of archived names. libarchive has the read option `hdrcharset`.

## Decision

- Options → Name encoding lists the open archive again with a code page from a fixed list
  (`core/encodings.py`). The default is "As stored". The choice belongs to the open
  archive, is used when listing and extracting it, and is not saved. A job takes it when it
  is ordered, so a queued job keeps it. Find reads every archive as stored.
- The libarchive worker sets `hdrcharset=<code page>`, without a format prefix.
- A RAR4 archive with a chosen code page is listed and extracted by libarchive instead
  of `rar`, so that both read the names the same way.
- RAR5, 7z and ARJ ignore the choice: the archive is listed again and the mark returns to
  "As stored".
- A name that cannot be converted makes the whole listing fail, and the previous list stays.
- While a code page is in use, delete, rename and comment are not offered. Editing reads
  the names as stored, so a chosen name could match no entry, or another one.

## Observed (libarchive on Fedora 44)

- A name marked as UTF-8 in a ZIP is the same under every choice.
- A name without the mark is converted even if it happens to be valid UTF-8.
- A name that cannot be converted gives a warning and no name.

## Limits

- RAR4 has only been tried with a hand-built archive of one stored file. Volume sets are
  refused; encrypted and solid archives are not tested; the comment is not shown. Self-extracting RAR4 files stay with `rar`,
  so the choice has no effect on them.
- Testing an archive and repairing it use the names as stored.
- Adding files to a ZIP compares names as stored, so a file can be added beside an entry
  that looks like it has the same name.
- The archive comment is not converted.
- The notice about RAR4 names that are not UTF-8 depends on what `rar` prints for them,
  which is not verified.
