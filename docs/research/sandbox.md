# A sandbox around `rar`

Status: measured 2026-12-31 with a throwaway prototype, before anything was built.
The decision and the result are in ADR 0010.

Question: can `rar` be kept away from the user's other files without breaking it?

Measured with RAR 7.30, kernel 7.3 (Landlock ABI 11), by tracing file calls through
the integration tests and then running them with Landlock rules per command:

- Outside its arguments and working folder, `rar` reads `~/.config/rar`, system files
  and `/dev/urandom`. The tracer sees library calls only, not direct system calls.
- Day 41 already extracts, repairs and edits in a private folder, so strict rules fit:

| Command | Reads | Writes |
|---|---|---|
| List, test, print comment | the archive's folder | nothing |
| Extract, repair, rebuild | the archive's folder | the private folder |
| Delete, rename, comment, lock | the private copy's folder | the same |
| Create, update | everything (the user chose the files) | the target's and private folder |

- 139 of 141 tests passed. The other two replace the same Python class as the
  prototype did, and never reached `rar`.
- A stand-in for a hijacked `rar x` could not read or write in the home folder,
  write beside the archive or open a TCP connection. It **could read** the other
  files in the archive's folder.
- No measurable extra start time (4.7 ms with and without).

The rules can be set in a short-lived thread that starts `rar`: Landlock follows the
thread, so no helper program is needed. An older kernel without Landlock must run as
today. UDP and local sockets are not covered.
