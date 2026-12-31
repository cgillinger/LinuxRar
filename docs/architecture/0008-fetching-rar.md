# ADR 0008: Getting RARLAB's rar

Status: decided by the product owner and implemented 2026-12-31.

## Purpose
Someone who has installed Day 41 can start using it without unpacking and
copying `rar` by hand.

Day 41 wants to be on good terms with RARLAB: users get RAR from RARLAB's own page,
see RARLAB's license, and get the package exactly as RARLAB made it.

## Decision
- When neither `rar` nor `unrar` is found, the first start shows a dialog with a
  button that opens RARLAB's download page. The user downloads the file. Day 41
  itself never uses the network.
- While the dialog is open it looks for `rarlinux-*.tar.gz` in the desktop's
  download folder. A file saved elsewhere is chosen by hand: a program cannot
  know where a browser saved something. Half downloaded files are ignored.
- RARLAB's license, from the package itself, is shown before installing, and
  accepting takes a deliberate click.
- The whole package goes unmodified into `$XDG_DATA_HOME/day41/rar`, for this
  user only. A `rar` in `PATH` or the usual folders is always used first. The
  downloaded file is left where it is.
- We keep the SHA-256 of packages we have checked. Any other version can be
  installed too, but the dialog says that we do not know the file.
- x86-64 only. Not offered when `DAY41_RAR` is set.

## Rejected
- **Downloading in the app.** RARLAB's license restricts download software and
  bundling without written permission, and a fixed checksum would need a new
  Day 41 for every new RAR.
- **Fetching during the RPM installation.** It would run as root, need the
  network, and could not show a license to accept.
