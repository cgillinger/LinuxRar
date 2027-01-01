# Archive formats

What you can do depends on the format.

| Format | Open and extract | Create | Change |
|---|---|---|---|
| RAR | Yes | Yes | Yes |
| ZIP | Yes | Yes | Yes |
| 7z | Yes | Yes | No |
| TAR, plain or packed with GZ, BZ2, XZ or ZST | Yes | Yes | No |
| ISO, CAB, ARJ, LZH, CPIO, DEB, RPM, XAR, single packed files | Yes | No | No |

"Change" means adding to an existing archive, and deleting, renaming and commenting inside it. Locking, recovery records, repair and recovery volumes are for RAR only.

## What you need

RAR needs RARLAB's program, see [RAR and your license](rar-engine.md). The other formats need `libarchive` and `7z` from your Linux distribution. They need no license.

## Testing and viewing

All formats that can be opened can also be tested, and their files can be viewed and copied out.

## Comments and locks

A locked RAR archive cannot be changed. The comment of an archive is shown to the right of the list; Options → File list → Comment pane hides it.
