# ADR 0002: How rar is invoked

Status: accepted 2026-12-30. Observations are from RAR 7.30 (trial mode) on Fedora 44.

## Rules
- Argument lists only, never a shell. `--` precedes archive and file names.
- `-cfg-` is always passed so a personal `.rarrc` cannot alter results.
- Passwords go through stdin using bare `-p` or `-hp`, never in argv, which is
  readable in `/proc`. Creating asks twice, reading asks once.
- When no password is available, pass `-p-` so the engine cannot prompt.

## Observed behaviour to handle
- A wrong password through stdin exits with 12 (read error) after a second
  prompt, not 11. Exit 11 was seen only with the password in argv.
- `rar lt` prints names raw. A name containing a newline can imitate a field
  such as `Name:`. libarchive 3.8.7 returned the same name intact.
- libarchive cannot list archives with encrypted headers, and it failed at the
  end of a multi-volume set.
- Fedora's `7z` could not open RAR5 archives.
- SIGTERM during an update exited 255, left the original archive unchanged and
  removed the temporary file.
