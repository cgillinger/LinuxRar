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
- [ ] Repair volumes one by one, and old `.r00` volume names. Done and tested with automatic tests, not by hand: each volume repaired from its recovery record and the whole set tested; opening, listing, testing and repairing sets with `.r00` names (RAR5 sets renamed, since RAR 7.30 makes none). Not verified: a real old RAR4 set, and reconstruction with old-style recovery volumes

## Stage 4: archive editing and the full Add and Extract dialogs
Done:
- [x] View with an internal viewer (text, hex); open an archived file in its program
- [x] Update an archive when a file opened from it was changed
- [x] Delete, Rename, Comment (show, edit, from file), Lock, Save archive copy as
- [x] Update modes: skip existing, synchronize
- [x] Extract: update and freshen modes, subfolder per archive, delete archive
- [x] Extract: paths relative, full, none; modification time; owner (restoring needs root, not tested)
- [x] Delete files after archiving: delete, move to trash, wipe
- [x] Files tab: exclude masks, store without compression, path modes,
      separate archive for each file
- [x] Time tab: which times to store, filter by date
- [x] Backup tab: name by date mask, keep previous versions
- [x] Options tab: quick open information, BLAKE2, identical files as references,
      hard links as links, threads (effect of quick open and threads not measured)
- [x] Advanced tab: long range search (effect not measured)

Next round:
- [x] Profiles: built-in, save, organise, default (built-in names not confirmed against WinRAR; no passwords)
- [ ] Copy and paste through the clipboard and copy full names: done. Dragging out of an archive: done (extracted to a temporary folder when the drag starts, as Ark does; tried by automatic tests, not by hand)
- [x] Dropping files on an open archive adds them (tried by hand in KDE Plasma with 0.2.1)
- [x] Job queue: further jobs wait, never run in parallel. When done: nothing, sound, notification, sleep, shut down
- [x] Update mode "ask before overwrite"
- [x] Filter by age; time precision; archive time (-tn/-to/-ta/-tb/-ts/-tk/-tl; tested with rar 7.30)
- [x] Print the file list (our own key, Ctrl+Alt+P; tested offscreen to a PDF, never on a printer)
- [x] Comment without opening the archive
- [ ] Delete permanently on disk (Shift+Del): built, tested with fakes (no engine involved)
- [x] Ask afterwards whether to delete an extracted archive

## Stage 5: tools, view and settings
- [x] Wizard (tested offscreen; pages not compared with WinRAR's wording)
- [x] Find files: masks, text and hex content, in folders and in archives, results window
- [x] Info for files and folders, with an estimate of compression (estimate by zlib sample; not compared with WinRAR's figures)
- [x] Convert archives (RAR/ZIP/7z/TAR; tested with rar 7.30)
- [x] Benchmark (Day 41's own measurement on a fixed data set; not comparable with WinRAR's figures)
- [x] Generate report (HTML, text) (tested offscreen)
- [x] Scan for viruses with an installed scanner (clamscan only; tested with a fake scanner and, if present, the real one on EICAR)
- [x] Convert to SFX and remove SFX (Linux module only; tested with rar 7.30)
- [x] Favorites with Ctrl+1 to Ctrl+0, archive history (menu placement not confirmed against WinRAR)
- [x] Folder tree (Ctrl+T); menu placement not confirmed against WinRAR
- [x] Address list (F4), disk list (Ctrl+D), root (Ctrl+\); menu placement not confirmed against WinRAR
- [x] Flat view (Ctrl+H), comment pane, column choice (tested offscreen; menu placement not confirmed against WinRAR)
- [x] Select by mask, deselect by mask, invert (numpad +, -, *; tested offscreen; menu placement not confirmed against WinRAR)
- [x] Ctrl+E goes to the archive filter field (our key, not WinRAR's)
- [x] List view (tested offscreen; not confirmed against WinRAR)
- [x] Default password (Ctrl+P) and key icon (session only, same archive only; keyring not built on purpose)
- [x] Settings: General, Compression, Paths, File list, Viewer, Security and Integration (content not confirmed against WinRAR; tested offscreen)
- [x] Choose and order toolbar buttons, themes, export and import settings (toolbar buttons, themes, export/import; tested offscreen)
- [x] Name encoding for old archives (ZIP tested; RAR4 not verified)
- [x] Help topics, F1 (written by us, not WinRAR's help; tested offscreen, not tried by hand)
- [x] Error log (content not confirmed against WinRAR; tested offscreen)

## Stage 6: desktop integration
- [ ] File associations, menu entry, icon in the menu (in the RPM)
- [x] Notifications: a long job is done (tried by hand in KDE Plasma with 0.2.1)
- [ ] Dolphin menu with WinRAR's choices: Extract files, Extract Here, Extract to
      folder, Add to archive, Add to "name.rar", Test archive (adding
      and testing tried by hand in Dolphin with 0.1.1, the other commands only by
      automatic tests; a static menu cannot show the archive's name in its labels)
- [ ] The same menu for Nautilus (written and unit-tested; not yet tried in GNOME)
- [x] Swedish translation, chosen by the system's language (some technical
      details are still in English)
- [x] RPM for Fedora (built and installed in a clean Fedora 44 by GitHub Actions)

## Stage 7: other formats
- [x] Volumes for ZIP and 7z (7z `.001` scheme; WinRAR's `.z01` reading not verified)
- [x] Create, update and extract ZIP
- [x] Delete, rename and add in existing 7z and TAR archives (tested with 7-Zip 26.06 and
      libarchive; not tried by hand)
- [x] Extract 7z, TAR, GZ, BZ2, XZ, ZST, ISO, ARJ, RPM (ISO and ARJ tried with small
      samples made for the tests)
- [x] DEB: the three outer members, tried with samples made by GNU ar 2.46.1 and by hand
- [ ] CAB and LZH: containers tried with hand-built stored samples only; compressed data
      (MSZIP, LZX, Quantum, `-lh5-`) and files from a real writer are not tried (ADR 0011)
- [ ] ACE: no free program known to unpack it

## Better than WinRAR on Linux
- [x] Keep tags, comments, access lists and holes in sparse files (ADR 0007)
- [x] Report skipped pipes, sockets and devices instead of dropping them silently

## Not built on purpose (owner, 2027-01-01)
- "Allow absolute paths in symbolic links" on extract: it would undo the sandbox
  (ADR 0010) and the never-`-ola` rule (ADR 0002). A restriction, not a Linux limit.
- "Open shared files" (`-dh`): Linux has no mandatory sharing locks, so it does nothing.
- Saved passwords in the desktop keyring: not now; a session password (Ctrl+P) instead.
- Windows SFX modules: not until RARLAB has answered whether they may be used;
  asked after their reply to the first mail. Only the Linux console module is used.

## Cannot exist on Linux
- NTFS streams, NTFS security data, the "Compressed" and "Archive" attributes.
- Windows self-extracting archives with a graphical window. RAR for Linux ships
  one console module; whether another module can be used legally is to be checked.
- Creating the old RAR4 format: the manual of RAR 7.30 has no such switch.
- Send by e-mail inside the engine (`-ieml`, Windows only). We can open the
  desktop's mail program with the archive attached instead.
- Settings in the Windows registry and `WinRAR.ini`.
