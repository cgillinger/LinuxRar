# ADR 0010: Confine `rar` with Landlock

Status: accepted by the product owner 2026-12-31; first released in 0.3.0.

- The purpose is that an archive which takes over `rar` through a bug cannot reach
  the user's other files, while everything that worked before still works.
- Every call that opens an archive is confined. What it may reach follows from the
  command, in one place, `backends/rar/sandbox.py`:

| Command | Reads | Writes |
|---|---|---|
| List, test, print comment | system files, the archive's folder | nothing |
| Extract, repair, rebuild | the same | Day 41's private folder |
| Delete, rename, comment, lock, recovery record | the same | the folder of the private copy |
| Create, update | everything: the user chose the files | the target's folder |
| Add or remove an SFX module | the archive's folder and the module | the folder of the private copy |

- Also blocked: TCP connections, and signals and abstract sockets to other programs.
- Calls without an archive (version, license) are not confined. They read nothing
  hostile, and `rar` looks for its key by reading the whole home folder.
- Volumes that are links to another folder are let through only if the target is a
  RAR file. Otherwise a planted link would open any file.
- When updating, `-w` puts the engine's temporary file in the target's folder. It
  used to end up among the user's sources.
- Landlock follows the thread, so a short-lived thread is confined, starts `rar` and
  ends. No helper program, no root.
- A kernel without Landlock ABI 3 (Linux 6.2) runs as before, unprotected.

## Limits

- Other files in the archive's own folder can still be read.
- Updating an existing archive reads everything, although that archive may be hostile.
  A plain update works directly on the archive, so the files beside it can be changed too.
- UDP and named local sockets are not blocked.
- Day 41 itself, which parses the engine's output, is not confined.

Verified on ext4, tmpfs, overlay, a bind mount and fuse-overlayfs. Network drives
(NFS, SMB, sshfs) are not tested. Measurements: `docs/research/sandbox.md`.
