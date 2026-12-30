# ADR 0006: Repair and recovery

Status: accepted 2026-12-30.

- The purpose is that a user with a damaged archive gets back as much as
  possible, and is told plainly what was saved and what was not.
- **Never make it worse.** Repair writes a copy and leaves the original alone.
  Reconstruction works in a private folder beside the volumes. A damaged volume
  is only renamed to `<name>.bad`, never deleted, once its replacement is ready.
- **Test, do not trust.** The verdict comes from testing the result file by file.
  The engine's exit code and text are only details: RAR 7.30 exits 0 after a
  repair that lost data, and after "Reconstruction impossible".
- With a recovery record the engine writes `fixed.<name>`; without one, or when
  the damage is too large, `rebuilt.<name>`. The names are kept, as in WinRAR,
  with a number added rather than overwriting a file.
- Repair needs a key from day 41 (ADR 0004). Testing never does.
- Wording for the user: "repaired" only when everything tests fine. Otherwise
  the counts and names of intact, damaged and lost files.

## Measured with RAR 7.30

Ten stored files of 200 kB, 5 % recovery record, a handful of runs:

- One damaged block of 4 % was fully recovered; 4.5 % lost one file.
- Ten scattered hits of 16 bytes were recovered. With 25 or more nothing was
  recovered. A record protects against a bad area better than against many
  small errors spread over the whole archive.
- An undamaged archive with a record gives no output file; we copy and verify it.

## Limits

- Volumes are repaired with recovery volumes, not with Repair.
- Old-style volume names (`.r00`) are not supported for reconstruction.
- A copy rebuilt from an archive that could not be listed is never called
  complete, since nobody can know what is missing.
- Not verified: file systems without hard links (FAT, exFAT), sets of ten or
  more volumes, and rollback when swapping volumes fails halfway.
