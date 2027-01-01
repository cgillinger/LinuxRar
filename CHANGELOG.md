# Changelog

## 0.12.0 – 2027-01-01

### Added

- The RPM recommends ClamAV, so Tools → Scan archive for viruses works after installing Day 41; the freshclam service keeps the signatures current.
- The scan says plainly when ClamAV has no signatures yet, instead of showing libclamav's error.
- Tools → Benchmark (Alt+B) measures compression and test speed of the installed engine on a fixed data set; the figures are Day 41's own and not comparable with WinRAR's.
- Existing 7z and TAR (plain, GZ, BZ2, XZ, ZST) archives can be changed: delete, rename and add. A TAR archive is packed again as a whole, at the default level of its compression.
- Settings → Toolbar chooses and orders the toolbar buttons, with large or small icons, with or without text; Reset restores WinRAR's order.
- Settings → General → Theme: the system's colours, a light or a dark palette, or Fusion.
- File → Export settings and Import settings carry settings, profiles and favorites in one file, without passwords or keys.
- 7z and ZIP can be split into volumes (`name.7z.001`, `name.zip.001`, …); ZIP volumes need `7z`.
- Any volume of such a set opens the whole set, and split ZIP sets (`.z01`, …, `.zip`) made by Info-ZIP can be opened and extracted. Sets made by WinRAR are not verified.

### Changed

- Deleting the archive after extracting now removes all files of a 7z or ZIP volume set; before, the set was kept.

## 0.11.0 – 2027-01-01

### Added

- Tools → Scan archive for viruses runs ClamAV's clamscan on the unpacked contents when it is installed.
- Info (Alt+I) works for files and folders on disk too, with a size breakdown by type and a compression estimate.
- Tools → Generate report (Alt+G) writes what an archive holds, or several selected archives, as plain text or HTML, to save or show.
- File → Print (Ctrl+Alt+P) prints the file list with its columns: the selected rows, or all.
- Tools → Wizard guides through unpacking, creating and adding, as in WinRAR.
- Tools → Convert archives (Alt+Q) turns archives into RAR, ZIP, 7z or TAR; the original is kept unless you ask to move it to the trash.
- Tools → Convert archive to SFX (Alt+X) makes a Linux console self-extractor with RARLAB's module, and removes the module from one; Windows modules are not used.

## 0.10.0 – 2027-01-01

### Added

- The Add dialog's Time tab filters files by age or date, chooses which times are stored, and keeps or sets the archive time.
- Help → Help topics (F1) explains Day 41 in English and Swedish.
- Settings → Security: masks of file names that Extract leaves out of the destination, and what Day 41 always enforces.
- Settings → Integration: make Day 41 the default per format; shows whether the Dolphin and Nautilus menus are installed.
- “Log errors to a file” on Settings → General, with a button that opens the log.
- File → Session password (Ctrl+P) keeps a password for the open archive until the window closes; a key in the status bar shows it is set.

## 0.9.0 – 2027-01-01

### Added

- Favorites menu: add the folder or archive shown (Ctrl+F), organise the list, and open the first ten with Ctrl+1 to Ctrl+0.
- The File menu lists the last ten archives that were opened, with “Clear history”.
- Options → Folder tree (Ctrl+T) shows the folders of the disk or of the open archive to the left of the list.
- File → Disk list (Ctrl+D) goes to the home folder, `/` or a mounted volume.
- File → Go to root (Ctrl+\\) goes to `/`, or to the root of the open archive.
- F4 opens a list of the last 20 folders and archives visited.
- Select, deselect and invert by mask: numpad +, - and *, or the Commands menu.
- A right-click on the column headers chooses the columns; “Reset columns” restores them.
- Options → File list → Flat view (Ctrl+H) shows every file of an archive with its path.
- Options → File list → Comment pane hides the archive comment.
- Ctrl+E goes to the “Find in archive” field.
- Options → File list → List shows names only, in columns; Details is the table.

### Changed

- The Options menu now opens with Alt+N; Alt+S opens Favorites.

## 0.8.0 – 2027-01-01

### Added

- Options → Name encoding reads the file names of old ZIP and RAR archives in a chosen code page (CP437, CP866, Windows-1251 and more).
- Long range search (RAR's -mcl) can be set in the Add dialog.
- Repair works on a volume set: every volume is repaired from its own recovery record, with one summary. New copies are written; the originals are not changed.
- Sets with old-style volume names (`.rar`, `.r00`, …) can be repaired the same way and are accepted by “Reconstruct missing volumes” (reconstruction with old-style names is not verified).
- Shift+Del deletes files and folders on disk permanently, after asking.
- Extract can ask, when everything was extracted, whether to move the archive to the trash.
- Alt+M on a selected RAR or ZIP file edits its comment without opening the archive.
- The Add window has the update mode “Ask before overwrite”: replace all, skip all or choose.

### Fixed

- Opening, testing or extracting a later volume now starts from the first volume of the set.
- A missing volume is now named.
- ZIP, 7z and TAR archives can no longer fill the disk when extracted: extraction stops when the free space or a million files would be exceeded, as for RAR.

## 0.7.0 – 2027-01-01

- A right-click menu in GNOME's Files (Nautilus) with the same commands as in Dolphin, when the nautilus-python package is installed.
- Files can be dragged out of an archive into a file manager (up to 256 MiB per drag).
- The computer is no longer allowed to go to sleep during a job on GNOME too.
- Dolphin's right-click menu for an archive now always lists Extract, Extract Here, Extract to folder, Test, Add and Add to name in that order, and no longer shows a second Add group for ZIP, 7z and TAR.

## 0.6.0 – 2027-01-01

- First start: “Get RAR” handles a cancelled download, the wrong file, a package for another kind of computer and a browser that does not open, each with a plain sentence; RAR installed while only `unrar` was present works at once; “Get RAR…” in the Help menu for as long as RAR is missing; the notice about a missing RAR says how to get it from within Day 41.
- A key that cannot be imported now says why, for example that RAR has to be installed first.
- A warning at start when the installed `rar` is older than 7.30, which fixes a security problem.
- Deleting an archive after extracting it now removes all files of an old-style volume set (`.rar`, `.r00`, `.r01`, …), not only the first.
- A second Day 41 starting at the same moment can no longer remove the folder for files opened out of an archive.
- Every release on GitHub now gets its RPM attached automatically.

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
