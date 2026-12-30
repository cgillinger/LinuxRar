# ADR 0004: Evaluation period and license key

Status: accepted 2026-12-30 (product owner). Planned for stage 2, not implemented.

## Decision
RARLAB lets anyone test RAR for at most 40 days; after that a license is
required. Day 41 follows that:

- With a key the engine accepts: no counter, no reminder, all functions.
- Without a key, days 1 to 40: all functions. The title bar shows
  "evaluation copy, day N of 40".
- Without a key, from day 41: creating, changing and repairing RAR archives
  asks for a key. Opening, testing and extracting always keep working, so
  nobody is locked out of their own files.

## Rules
- The engine alone decides whether a key is valid. We only read its answer.
- Day 1 is the first start with a rar engine present and no accepted key. The
  date is stored under `XDG_STATE_HOME`. It can be reset by the user; we add no
  protection against that and never send it anywhere.
- A clock set back never gives a negative day. A missing or unreadable date
  starts a new period rather than blocking.
- Other formats never need a key.
- From day 41 without a key, reading runs RARLAB's `unrar`, never `rar`: the
  UnRAR license is free of charge without a time limit, and `unrar` comes in the
  same download. UnRAR's source may not be used to build a RAR archiver, so we
  only run the finished program.

## Open
- Whether RAR for Linux reacts by itself after 40 days is not verified.
