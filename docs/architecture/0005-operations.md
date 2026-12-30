# ADR 0005: Creating, extracting and testing

Status: accepted 2026-12-30.

- **Extraction is staged.** The engine extracts into a new private folder inside
  the destination, so the final step is a rename on the same disk. Only then do
  we compare with existing files and ask, replace, skip or rename. A cancelled
  or failed job leaves the user's existing files as they were.
- Links are moved into place last, so a link from the archive can never redirect
  a file from the same archive. `-ola` is never passed; the engine then skips
  links that point out of the destination and exits 1, which is reported.
- `-limd` is set from the free disk space, so an archive bomb cannot fill the disk.
- **Creating a new archive** goes to a temporary name beside the target and is
  renamed when finished. Updating an existing archive relies on the engine,
  which works on a temporary copy (verified: original unchanged after SIGTERM).
- **Pause** is SIGSTOP and SIGCONT to the engine's process group (verified).
- **Progress**: the engine separates percentages with backspaces, and they can
  appear in the middle of a line. With `-idn` only the total is printed.
- **License**: the engine's banner says "Registered to <name>", or "Trial
  version" when it has no accepted key. A nonsense key gives the trial banner
  and no error. The engine contains the search folders `~/.config/rar`,
  `/etc/rar`, `/usr/lib`, `/usr/local/lib` and `/usr/local/etc`, and the names
  `rarreg.*` and `.rarreg*key`. Imported keys go to `~/.config/rar/rarreg.key`.
  Verified with a genuine key from 2017 and RAR 7.30: the engine finds it both
  there and as `~/.rarreg.key`, and prints "Registered to <name>".
