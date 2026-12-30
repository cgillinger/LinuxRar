# WinRAR parity checklist

Goal (product owner, 2026-12-30): every WinRAR function exists in Day 41. The
only exceptions are functions that cannot exist on Linux, listed at the end.

Sources: WinRAR's help file (a public mirror, partly older than 7.30) and the
manual of RAR 7.30 for Linux. An item is ticked only when it works through the
window with the real engine. Newer WinRAR functions missing from that help file
may be missing here too.

## Stage 2 (done)
- [x] Browse disk and archives in one window, `..`, Up, address bar, sorting
- [x] Add: name, method, dictionary, volumes, solid, recovery record, test
- [x] Add: password, encrypt file names
- [x] Update modes: add and replace, add and update, freshen
- [x] Extract To, extract without confirmation, extract selected files
- [x] Overwrite modes ask, overwrite, skip, rename; keep broken files; show folder
- [x] Test, Info for an archive, find by name in the open archive
- [x] Progress with Background, Pause, Cancel
- [x] License key import and evaluation period

## Stage 3: recovery (done)
- [x] Repair, Protect (recovery record on an existing archive)
- [x] Recovery volumes, reconstruct missing volumes
- [ ] Repair volumes one by one, and old `.r00` volume names

## Stage 4: archive editing and the full Add and Extract dialogs
- [ ] View with an internal viewer (text, hex); open an archived file in its program
- [ ] Delete, Rename, Comment (show, edit, from file), Lock, Print
- [ ] Copy and paste through the clipboard, drag files out, copy full names
- [ ] Save archive copy as
- [ ] Update modes: ask before overwrite, skip existing, synchronize
- [ ] Extract: update and freshen modes, subfolder per archive, delete archive
- [ ] Extract: paths relative, full, none; file times; allow absolute links, with a warning
- [ ] Delete files after archiving: delete, move to trash, wipe
- [ ] Files tab: exclude masks, store without compression, path modes,
      separate archive for each file
- [ ] Time tab: which times to store, precision, filter by age or date
- [ ] Backup tab: name by date mask, keep previous versions, open shared files
- [ ] Options tab: quick open information, BLAKE2 checksums, identical files as
      references, hard links as links, threads, long-range search
- [ ] When done: nothing, sleep, shut down; wait for other jobs; job queue
- [ ] Profiles: built-in, save, organise, default
- [ ] Update an archive when a file opened from it was changed

## Stage 5: tools, view and settings
- [ ] Wizard
- [ ] Find files: masks, text and hex content, in folders and in archives, results window
- [ ] Info for files and folders, with an estimate of compression
- [ ] Convert archives, Generate report (HTML, text), Benchmark
- [ ] Scan for viruses with an installed scanner
- [ ] Convert to SFX and remove SFX (the Linux module)
- [ ] Favorites with Ctrl+1 to Ctrl+0, archive history
- [ ] Folder tree (Ctrl+T), flat view (Ctrl+H), comment pane, list view, column choice
- [ ] Disk list (F4, Ctrl+D), root (Ctrl+\), select by mask, invert
- [ ] Default password (Ctrl+P) and key icon; saved passwords in the desktop's keyring
- [ ] Settings: General, Compression, Paths, File list, Viewer, Security, Integration
- [ ] Choose and order toolbar buttons, themes, export and import settings
- [ ] Name encoding for old archives, error log, Help topics

## Stage 6: desktop integration
- [ ] File associations, menu entry, icon in the menu, notifications
- [ ] Dolphin and Nautilus menus with WinRAR's choices: Extract files, Extract
      Here, Extract to folder, Add to archive, Add to "name.rar", Test archive
- [ ] Swedish translation, RPM

## Stage 7: other formats
- [ ] Create, update and extract ZIP
- [ ] Extract 7z, TAR, GZ, BZ2, XZ, ZST, ISO and the older formats WinRAR opens
      (exact list to be checked against the current WinRAR)

## Better than WinRAR on Linux
- [ ] Keep tags, comments, access lists and holes in sparse files (ADR 0007)
- [ ] Report skipped pipes, sockets and devices instead of dropping them silently

## Cannot exist on Linux
- NTFS streams, NTFS security data, the "Compressed" and "Archive" attributes.
- Windows self-extracting archives with a graphical window. RAR for Linux ships
  one console module; whether another module can be used legally is to be checked.
- Creating the old RAR4 format: the manual of RAR 7.30 has no such switch.
- Send by e-mail inside the engine (`-ieml`, Windows only). We can open the
  desktop's mail program with the archive attached instead.
- Settings in the Windows registry and `WinRAR.ini`.
