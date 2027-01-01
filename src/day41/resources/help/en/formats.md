# Archive formats

What you can do depends on the format.

| Format | Open and extract | Create | Change |
|---|---|---|---|
| RAR | Yes | Yes | Yes |
| ZIP | Yes | Yes | Yes |
| 7z | Yes | Yes | Yes |
| TAR, plain or packed with GZ, BZ2, XZ or ZST | Yes | Yes | Yes |
| ISO, CAB, ARJ, LZH, CPIO, DEB, RPM, XAR, single packed files | Yes | No | No |

"Change" means adding to an existing archive, and deleting and renaming inside it. Only RAR and ZIP archives have comments.

The changed archive is written as a new file beside the old one, checked, and only then put in its place, so you need free space for it. Changing a TAR archive packs the whole of it again, at the normal level of its compression. Locking, recovery records, repair and recovery volumes are for RAR only.

## What you need

RAR needs RARLAB's program, see [RAR and your license](rar-engine.md). The other formats need `libarchive` and `7z` from your Linux distribution. They need no license.

## Testing and viewing

All formats that can be opened can also be tested, and their files can be viewed and copied out.

## Comments and locks

A locked RAR archive cannot be changed. The comment of an archive is shown to the right of the list; Options → File list → Comment pane hides it.
