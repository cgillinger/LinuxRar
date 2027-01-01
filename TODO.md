# TODO

The product goal is full WinRAR parity. The complete checklist, item by item, is
`docs/research/winrar-parity.md`; tick it only when something works for real.

## Who it is for

People who bought a WinRAR license and moved to Linux (product owner, 2027-01-01).
Anyone may use the app, but the typical user comes from Windows, knows WinRAR's
window, words and shortcuts, and may not know Linux conventions. KDE and GNOME
users are both wanted. Every choice below is measured against that user.

## Done

Item by item in the checklist. In short: stages 1, 2 and 7; stage 3 except volume-by-
volume repair and old `.r00` names; stage 4 except the items in pass B below; Find and
Settings from stage 5 (ADR 0012); notifications, Swedish and the RPM from stage 6.
The Dolphin menu is proven for Add and Test only.

## Plan (2027-01-01)

Drawn up by the architect, reviewed by Astra (`docs/research/astra-review-2027-01-01.md`),
decided by the owner. Order follows what the target user meets first: getting the
app and the engine in, then the desktop, then daily work, then the rest.

One branch per pass, merged when `ruff check`, `ruff format --check`, `mypy` and
`pytest` with the real engine are green (skips reported), then a beta. Each pass ends
with the owner's manual protocol: fresh install, upgrade, English and Swedish,
keyboard only, KDE and GNOME. An item is ticked in the checklist only after that.

A. Getting in (3 h + owner's test): first run proven end to end on clean Fedora KDE and
   GNOME: download of the right RARLAB package, cancelled download, wrong file, the
   engine installed, `rarreg.key` imported, invalid key, offline start. RPM attached
   to every release; COPR paused until RARLAB has answered about shipping `rar`.
   File associations and menu entry proven by hand.
B. Desktop (done 2027-01-01 in 0.7.0 except the hand proofs in Dolphin, Nautilus and GNOME): the six menu commands proven in Dolphin and the same menu in
   Nautilus; one menu for mixed selections (archives with other files) in a fixed
   order; the archive's name in the labels only if a KIO plugin also solves that;
   sleep inhibit on GNOME (`org.gnome.SessionManager`); dragging out of an archive
   investigated on Wayland in both desktops, and if it cannot be made reliable,
   documented and Copy/Paste made easy to find.
C. Daily work, loose ends (4 h): an unpack-size limit for non-RAR formats (expanded
   bytes, file count, temporary space) covering Extract, View, Copy and Find; name
   encoding for old Windows archives with a preview of decoded names and collision
   check; multipart usability: open a middle volume, find the first, name the missing
   one, old numbering; repair volumes one by one; update mode "ask before overwrite"
   for Add, kept apart from Extract's overwrite policy; filter by age (`-tn`/`-to`),
   time precision (`-ts`), archive time (`-tk`/`-tl`); comment without opening the
   archive; ask afterwards whether to delete the extracted archive, never after a
   partial, skipped, failed or cancelled extraction; Shift+Del on disk with
   confirmation. "Long-range search": find out what WinRAR means before building.
D. The window (done 2027-01-01 in 0.9.0, offscreen tests only; toolbar button choice not built, the ADR 0003
   order is fixed; menu placement not confirmed against WinRAR): folder tree Ctrl+T, flat view Ctrl+H, list view, comment pane,
   column choice, address list F4 (ADR 0003), disk list Ctrl+D, root Ctrl+\, select
   and deselect by mask and invert (numpad + - *), favorites Ctrl+1..0 and archive
   history (clearable, never passwords), a shortcut for the archive filter other than
   F3. Toolbar order from ADR 0003 stays the resettable default.
E. Settings and security (done 2027-01-01 in 0.10.0, offscreen tests only; xdg-mime default and the
   key icon not seen on a real desktop): tabs Security and Integration; session password
   Ctrl+P with key icon: lives until the window closes or the user clears it, shown
   as active, used by queued jobs of the same archive only, never saved; error log
   without passwords or key material; help topics written by us.
F. Tools (done 2027-01-01 in 0.11.0 except Benchmark, moved to H; offscreen tests only, plus real rar for Convert and SFX;
   the SFX result is never run, so self-extraction itself is unverified): Wizard for creating and extracting; Info for files and folders;
   plain-text Report, then HTML with escaped names; Convert archives; SFX to and from
   with the Linux console module, the target platform labelled, never run to inspect;
   "Scan for viruses" runs `clamscan` when installed, with the states clean,
   infected, not available, old signatures, limit reached, failed; encrypted contents
   are never reported clean; nothing is deleted automatically. Last: compression
   estimate, Benchmark, Print.
G. Formats (done 2027-01-01 in 0.12.0, about 1 h with 4 agents; automatic tests only): 7z and ZIP volumes
   (`.001` sets; WinRAR's `.z01` reading not verified), CAB/LZH/DEB samples (CAB and LZH stored only),
   text search in small packed files in the process (345 s → 0.4 s on 2000 files), and changing 7z
   (`d`, `rn`, `u`) and TAR (rewrite, always pax) with preservation tests and swap-in-place.
H. Last (done 2027-01-01 in 0.12.0, about 30 min with 2 agents; offscreen tests only): Benchmark (our own
   measurement), toolbar buttons with Reset to ADR 0003's order, export and import of settings (no passwords,
   keys or history), themes (Light/Dark switch to Fusion); README and checklist updated. ADRs are marked
   "tried by the owner" only after the owner's test, which is still to come.

Decided 2027-01-01 (owner, on the architect's recommendation):
- "Allow absolute links" on extract is not built: a deliberate restriction, not a
  Linux limit. It would undo the sandbox (ADR 0010) and the never-`-ola` rule
  (ADR 0002). Skipped links are named in the extraction result.
- No passwords in the desktop keyring for now; the session password only.
- SFX: the Linux console module for now. Windows modules are built only if RARLAB
  says yes; the question goes in the next mail, after they have answered the first one
  (sent 2026-12-31).
- GNOME and Nautilus are in scope.
- A switch that rar for Linux lacks is an engine limit for that version, listed as
  such, not as "cannot exist on Linux".

## Password help
- The words are English. No Swedish word list with a clear free license has been found.

## Small findings

- Info for an archive shows a packed size of zero and a ratio of 0% where libarchive gives no
  packed size (seen with TAR, CAB, LZH and DEB), instead of saying that it is not known.
- Find with text in 2000 `.gz` files of 1–4 KiB: 345 s through the worker, 0.4 s reading them in the
  process (measured with a script, one machine; `core/quickread.py`).
- Session password (0.10.0), two choices for the product owner to confirm: Add to the open archive
  uses it only to read encrypted names, it does not encrypt the added files with it (WinRAR's
  default password does); and a job that ends with a password error clears it, a fourth way of
  losing it beyond the three decided (window closes, another archive opened, Clear).
- Skip masks in Settings → Security are applied after staging: the files are still unpacked into
  the private folder and then discarded, so they count against the disk limit.
- Four tests in `test_rar_shell.py` and `test_rar_sandbox.py` skip with "no RAR engine"
  when rar is only in Day 41's private folder (seen in `packaging/prove-rpm.sh`); they
  start a process that does not find it there.
- Where Day 41 cannot install RAR itself (`DAY41_RAR` set, or not x86-64) the notice
  still tells the user to copy files by hand.
- "Get RAR" cannot be closed while a package is being installed, so the waiting job is
  never started twice. `locate` has no timeout, so a `rar` that never answers `-iver`
  would leave the dialog stuck with grey buttons.
- COPR is paused (owner, 2027-01-01) until RARLAB has answered whether `rar` may be
  shipped with Day 41: a package with `rar` can never go on COPR, so the answer decides
  whether there are one or two ways to distribute. `packaging/COPR.md` has the steps;
  the README says "not yet available".
- `test_copy_from_archive_extracts_first` timed out once in about 290 runs, and could not
  be provoked again. Cause unknown; look here if copying ever does nothing.
- No Day 41 menu in Dolphin when archives and other files are selected together, and
  no archive name in the labels. KIO's static menus show a file only when every
  selected file matches its MimeType and cannot filter per action; both need a C++
  KAbstractFileItemActionPlugin, which cannot be in a noarch RPM. Nautilus has both.
- Deleting an old-style volume set after extraction judges by the RAR4 header; tested
  against a hand-built header only, since rar 7.30 cannot write RAR4.
- The warning about an old `rar` checks `rar` only; an old `unrar` beside a current
  `rar` gets no warning.
- “Ask before overwrite” applies only exclude masks without “/” and “[” to its list of
  existing files; folder masks and the date filters are not applied, so the list can name
  files that the engine then leaves out.

## Other formats
- Not possible yet: changing 7z and TAR, ACE (pass G).
- Tags and extended attributes in TAR archives are neither stored nor restored.
- CAB and LZH are only tried with hand-built stored samples: MSZIP, LZX, Quantum and `-lh5-`
  data, and files from a real writer, are not.
- ZIP, TAR and the other libarchive formats and 7z stop extracting at the free space less a reserve (256 MiB, or a tenth of the free space when that is less) or at a million files (ADR 0011). The 7z limit is watched, not enforced: a very fast write can get past it before 7z is stopped.

## Desktop
- Sleep is held back through PowerManagement (KDE), gnome-session or an "idle" lock in logind; not tried on GNOME (pass B).

## Find
- Searching text in thousands of small packed files is slow: one or two programs are started for each (pass G).
- The filter field for the open archive has no shortcut since F3 opens Find (pass D).

## File systems
- NFS, SMB and sshfs are not tested.
- Pasting a folder onto a file system without `RENAME_NOREPLACE` and hard links (rclone) fails cleanly: the rename fallback cannot move a directory.

## Open questions
- Extracting into a folder the user has replaced with a link; today it is left alone and reported.
- Dragging files from Day 41 to another program has not been tried by hand.
