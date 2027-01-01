# Changelog

## Unreleased

### Added
- Every release on GitHub now gets its RPM attached automatically.

### Fixed
- Day 41 now warns at start when the installed `rar` is older than 7.30, which fixes a security problem.
- A second Day 41 starting at the same moment can no longer remove the folder for files opened out of an archive.
- Deleting an archive after extracting it now removes all files of an old-style volume set (`.rar`, `.r00`, `.r01`, …), not only the first.
- If the web browser cannot be opened from “Get RAR”, the address of RARLAB's page is now shown.
- Choosing the wrong file in “Get RAR” now gives one plain sentence instead of also showing a technical error.
- Installing a RAR package made for another kind of computer now says so, and Day 41 goes on looking for the right one. A working RAR is kept.
- Closing “Get RAR” while RAR was being installed could run the waiting job twice.

### Added
- “Get RAR…” in the Help menu, for as long as RAR is missing.
- The notice about a missing RAR now says how to get it from within Day 41 instead of asking for files to be copied by hand.
- RAR installed from Day 41 while only `unrar` was present now works at once, without a restart.
- A key that cannot be imported now says why, for example that RAR has to be installed first.

## 0.5.0 – 2027-01-01

- Find (F3): search for files by name, text or hex, in folders and in archives. F3 used to jump to the filter field, which is still there.
- Settings (Ctrl+S): language, default profile or format and compression, suggested folders, hidden files, sizes in bytes, and how the viewer starts.

## 0.4.0 – 2026-12-31

- ZIP: open, extract, test, create, change and encrypt.
- 7z and TAR (plain, GZ, BZ2, XZ, ZST): open, extract, test and create.
- Open and extract ISO, CAB, ARJ, LZH, CPIO, DEB, RPM, XAR and single packed files.
- The programs that read these formats run in a sandbox like `rar`.
- Without `rar`, Day 41 still works for everything but RAR.

## 0.3.1 – 2026-12-31

### Fixed
- Deleting, renaming, commenting and locking stood at 0 % while the archive was copied. The copying is now shown, and can be paused.
- Archives can be created and changed on file systems like an rclone mount, which have neither rename-without-replace, hard links nor file tags.

## 0.3.0 – 2026-12-31

- "When done" can also play a sound or show a notification.
- `rar` runs in a sandbox (Linux 6.2 or later): a malicious archive that exploits a bug in it cannot change your other files, or read those outside the archive's folder. Adding files to an archive is less strict, see ADR 0010.

### Fixed
- A rare crash when a window closed while background work was ending.
- Updating an archive put a temporary file among the files being packed.

## 0.2.1 – 2026-12-31

- The computer does not go to sleep by itself while a job is working (KDE Plasma).
- A notification when a job of at least 10 seconds ends while you are in another program.

### Fixed
- The password maker could make four words and then warn about them; five is now the fewest.

## 0.2.0 – 2026-12-31

- Password help: a memorable password of random words, and a warning for easy ones.
- Files dropped on an open archive are added to it; a single archive is opened.

### Fixed
- The Comment tab was hidden in the Swedish Add dialog.
- "1 folders" and similar.
- Add was offered for locked archives.
- Clearer messages for names with `*` or `?`, and names that RAR cannot store.

## 0.1.1 – 2026-12-31

### Fixed
- The Day 41 menu in Dolphin was hidden under Actions; it is now directly in the right-click menu.

## 0.1.0 – 2026-12-31 (first public beta)

- Browse folders and RAR archives in one window.
- Create, update, extract and test RAR archives, with progress, pause and cancel.
- Repair damaged archives, add recovery records, and rebuild missing volumes.
- View and open files in archives; delete, rename, comment and lock.
- All of WinRAR's archiving and extraction tabs that make sense on Linux.
- Optionally keep Linux tags, access lists and sparse files, which RAR drops.
- Compression profiles, copy and paste of files, a job queue, and sleep or shut down when done.
- Swedish user interface.
- RPM package, menu entry and a Dolphin menu with the usual choices.
- If RARLAB's `rar` is missing, a link to the download page, and installation of the downloaded file.
- Import a WinRAR key; a reminder when the 40-day evaluation period is over.

### Fixed
- A changed file that could not be put back into its archive was lost when the window closed.
- "Put each file to separate archive" put files such as `a.txt` and `a.jpg` in the same archive.
- Selecting every volume of a set extracted or tested the set once per volume.
- Archives created without a password were encrypted with the password `-`.
