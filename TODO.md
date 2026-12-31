# TODO

The product goal is full WinRAR parity. The complete checklist, item by item, is
`docs/research/winrar-parity.md`; tick it only when something works for real.

1. Foundation and measurement (done)
2. Daily use: open, extract, create, test, license (done)
3. Recovery: repair, recovery records, recovery volumes (done)
4. Archive editing and the full Add and Extract dialogs (done; profiles, clipboard, drag out and job queue are next)
5. Tools, view and settings (Find and Settings done, ADR 0012)
6. Desktop integration, Swedish, RPM
7. Other formats: ZIP, 7z, TAR variants, ISO (done, ADR 0011)

Password help
- The words are English. No Swedish word list with a clear free license has been found.

Small findings
- `test_copy_from_archive_extracts_first` timed out once in about 290 runs, and could not
  be provoked again. Cause unknown; look here if copying ever does nothing.
- ZIP, 7z and TAR files get both Add and Extract in Dolphin, in no fixed order.
- No Day 41 menu in Dolphin when RAR archives and other files are selected together.
  Offering Add for archives too would solve it, but KIO does not sort menu files, so
  Add could end up above Extract. Needs one menu file for both, or a KIO plugin.

Other formats
- Not possible yet: volumes for ZIP and 7z, changing 7z and TAR, ACE.
- Tags and extended attributes in TAR archives are neither stored nor restored.
- CAB, LZH and DEB are only covered by libarchive's own support; no real sample has been tried.
- Nothing limits how much ZIP, 7z and TAR archives may unpack to, except the disk.

Desktop
- Sleep is only held back where `org.freedesktop.PowerManagement` exists, as in KDE Plasma. GNOME needs its own call.

Find
- Searching text in thousands of small packed files is slow: one or two programs are started for each.
- The filter field for the open archive has no shortcut since F3 opens Find.

File systems
- NFS, SMB and sshfs are not tested.

Open questions
- Extracting into a folder the user has replaced with a link; today it is left alone and reported
- Dragging files from Day 41 to another program has not been tried by hand
