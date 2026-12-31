# ADR 0012: Searching files, and settings

Status: built 2026-12-31, not yet tried by the product owner

## Find

`core/find.py` searches folders and archives in a worker thread, without Qt.

- **It never asks and never follows links.** What cannot be searched (no permission, a password, damage, too large) is skipped, counted and listed with a reason. Only the open archive's own password is used, and only for that archive.
- **Names** come from the listing, so nothing is unpacked. A word without `*` or `?` matches any part of a name.
- **Contents** of archived files are unpacked to a private folder in Day 41's cache, searched and removed, at most 4 GiB at a time. 1 GiB of the disk is kept free. Stored sizes can lie, so the free space is also watched while unpacking.
- **Text** is looked for as UTF-8, UTF-16LE and Windows-1252. For an archive, text is looked for in the files it holds and not in its packed bytes; hex is looked for in both.
- An archive inside an archive is not opened. Office files, JAR, ISO, RPM and the like count as files, not archives (`formats.is_document`).
- A program is only taken for a self-extracting archive if it is named `.exe` or `.sfx`; reading into every program made a search of `/usr/lib64` many times slower.
- Every archive starts a sandboxed program, two for contents. Names of single packed files (`.gz` and the like) are known without it. Text in thousands of small `.gz` files is slow: 6 a second on a heavily loaded computer.
- At most 10,000 hits are shown.
- A search is not a job: archives can be created and extracted meanwhile (tested with ZIP and 7z).

F3 opened the filter for the open archive before. It now opens Find, as in WinRAR, and the filter field is still there.

## Settings

`core/settings.py` keeps `~/.config/day41/settings.json` with the same care as the profiles: known keys only, atomic writes, and a file that is not understood is kept aside. Values are read when they are needed, since two windows may be open.

- **One default for archiving.** The default profile decides. The format and compression in Settings only count without one, and the dialog says so.
- **Settings change what a window suggests, never what a label promised.** "Add to name.rar" and "Extract here" in Dolphin do the same thing whatever the settings are.
- No setting stores a password.
