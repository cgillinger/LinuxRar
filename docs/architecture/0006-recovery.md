# ADR 0006: Repair and recovery

Status: accepted 2026-12-30.

- The purpose is that a user with a damaged archive gets back as much as
  possible, and is told plainly what was saved and what was not.
- **Never make it worse.** Repair writes a copy and leaves the original alone.
  Reconstruction works in a private folder beside the volumes. A damaged volume
  is only renamed to `<name>.bad`, never deleted, once its replacement is ready.
- **Test, do not trust.** The verdict comes from testing the result file by file.
  The engine's exit code and text are only details. How it exits after a repair
  that lost data is to be measured in this stage.
- With a recovery record the engine writes `fixed.<name>`; without one, or when
  the damage is too large, `rebuilt.<name>`. The names are kept, as in WinRAR,
  with a number added rather than overwriting a file.
- Repair needs a key from day 41 (ADR 0004). Testing never does.
- Wording for the user: "repaired" only when everything tests fine. Otherwise
  the counts and names of intact, damaged and lost files.
