# ADR 0002: How rar is invoked

Status: accepted 2026-12-30. Observations are from RAR 7.30 (trial mode) on Fedora 44.

## Rules
- Argument lists only, never a shell. `--` precedes archive and file names.
- `-cfg-` is always passed so a personal `.rarrc` cannot alter results.
- Passwords go through stdin using bare `-p` or `-hp`, never in argv, which is
  readable in `/proc`. Creating asks twice, reading asks once.
- When no password is available, pass `-p-` so the engine cannot prompt.

## Observed behaviour to handle
- A wrong password through stdin gives 11 in some runs, and 12 (read error on
  stdin) when the engine prompts again and meets end of file. Both are handled.
- Listing a file that is not an archive exits 0; the missing header tells.
- `rar lt` prints newlines in names raw and other control characters as `\xNN`.
  A name can hold a complete forged entry that parses cleanly. The names must
  therefore also equal `rar lb` line by line; on any disagreement libarchive is
  the second opinion.
- A damaged archive exits 1 or 3 but may still list entries. They are shown
  with a warning.
- The engine expands `*` and `?` in the archive name, with no escape. Such a
  name is refused when it would match another file.
- libarchive cannot list archives with encrypted headers, and it failed at the
  end of a multi-volume set.
- Fedora's `7z` could not open RAR5 archives.
- SIGTERM during an update exited 255, left the original archive unchanged and
  removed the temporary file.

## Findings from stages 2 and 3 (RAR 7.30)

- `-p-` means "no password, do not ask" when reading, but when **adding** files
  it is the password `-`. Never pass it to `a`; a test checks this.
- Names that are not UTF-8 are left out silently with exit 0, so we refuse them first.
- `*` and `?` in a source name also match other files; refused when they would.
- A failed write makes the engine prompt and exit 12; reported as a write error.
- A refused password exits 6 when listing with `-v`, 13 when updating.
- `rc` and `r` exit 0 also when they failed or lost data (ADR 0006).
- `-as` with a missing source empties the archive; we refuse unreadable sources.
- `d` and `rn` treat `*` and `?` as wildcards; the result is compared with what
  was asked for before the archive is replaced.
- Deleting everything removes the archive file; refused.
- **Never pass `-ola`.** With it, an archive that holds a link `d` and a file
  `d/x` writes `x` outside the destination. Without it the link is refused.
