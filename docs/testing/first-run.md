# Getting in (pass A): what is proven, and the owner's protocol

## Proven by `packaging/prove-rpm.sh` (2027-01-01, release 0.6.0)

In a clean Fedora 44 container, against the RPM attached to the release by the
release workflow: the package installs with its dependencies; `day41 --help`
runs; the desktop file validates and Day 41 is the default application for RAR,
ZIP, 7z and tar.gz; icon and Dolphin menu files are in place; the test suite
passes against the installed package as an ordinary user, first without rar
(439 passed), then after RAR 7.30 was installed through Day 41's own installer
(575 passed; 16 skipped: four shell and sandbox tests that do not see a rar installed
in the private folder, the `zip` program missing, and the real-package tests that
want their variables in the full run).
`tests/integration/test_first_run_real.py` drives “Get RAR” with the real
package: a half-downloaded file is ignored, the whole one is found and installed
after the license is accepted, a package whose rar does not run is refused and a
working one kept, garbage keys are refused without their content in any message,
and the reminder comes after day 40. The real key was accepted in the same test
on the owner's machine, in a private home.

Not provable without a desktop, so it stays below for the owner. The earlier
steps that the script now covers are marked (auto).

## Owner's protocol

Run on two clean virtual machines with Fedora 44 Workstation (GNOME) and Fedora 44
KDE Plasma, made in GNOME Boxes or virt-manager, each with a browser and nothing else
installed. Snapshot each machine after the first login, and go back to the snapshot
before every run. Tick a step only when it went as written; write what happened
otherwise. One run takes about 25 minutes per desktop.

The protocol is written for a user who knows WinRAR and not Linux: every step that
needs a terminal is marked, and there should be none outside the setup.

## Setup (terminal allowed)
- [ ] Install the RPM from the release page with a double-click on the `.rpm` file
      (GNOME Software or Discover opens). If that fails, note it: it is a finding, and
      then use `sudo dnf install ./day41-*.rpm`.
- [ ] Day 41 is in the application menu, with its icon, under Utilities or Accessories.
- [ ] Swedish run: set the system language to Swedish in Settings and log in again.

## First start without rar
- [ ] Start Day 41 from the menu. The "Get RAR" dialog appears, in the right language.
- [ ] Pull the network cable (VM: disconnect the network). Click "Open download page":
      the browser opens and fails; Day 41 itself shows no error and is not frozen.
      Reconnect.
- [ ] Click "Open download page" again: rarlab.com opens. Download "RAR for Linux x64".
- [x] (auto) Cancel the download halfway (browser: pause or cancel). Day 41 shows nothing.
- [x] (auto) Download again and let it finish. Within two seconds the dialog shows "Found …"
      and RARLAB's license, with "Accept and install".
- [x] (auto) Choose file → pick any other file (a photo). A plain sentence says it is not a
      RAR package; the dialog is still usable.
- [ ] "Not now": the window opens, RAR buttons are grey, the notice says how to get RAR.
      Open a ZIP from the disk: it lists and extracts.
- [ ] Find the way back to "Get RAR" without restarting (menu or notice), accept the
      license: the dialog closes and the RAR buttons come alive.

## Key
- [ ] Title bar says "evaluation copy, day 1 of 40".
- [x] (auto) Import key with a text file that is not a key: plain refusal, no key text shown.
- [ ] Import your real `rarreg.key`: title bar loses the suffix; restart: still gone.
- [ ] Terminal: write `2026-01-01` into `~/.local/state/day41/evaluation-start` and
      remove `~/.config/rar/rarreg.key`. Start: the reminder appears with "Import key…".
      Press Escape: the window works. Start again: the reminder appears again.

## Desktop
- [ ] Double-click a `.rar` in Files (GNOME) and in Dolphin (KDE): Day 41 opens it.
      Right-click → Open with: Day 41 is listed with its icon for `.rar`, `.zip`, `.7z`.
- [ ] KDE only: right-click a `.rar`: the Day 41 commands are in the menu; "Extract here"
      and "Test archive" work. Right-click two folders: "Add to archive" works.
- [ ] GNOME: no Day 41 entry in the right-click menu is expected yet (pass B).
- [ ] Keyboard only: from the menu start to an extracted archive using Alt+E, Tab,
      Enter and Escape, without touching the mouse.
- [ ] Upgrade: install the previous release first, then this one over it. Settings and
      the key survive; the version in Help → About is the new one.

## Record
Date, desktop, version, which steps failed and how, as a GitHub issue per finding or
a list in `docs/testing/` with the date. The checklist in `docs/research/winrar-parity.md`
is ticked only for steps that passed on both desktops.
