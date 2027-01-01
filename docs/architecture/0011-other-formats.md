# ADR 0011: ZIP, 7z, TAR and other formats

Status: accepted by the product owner 2026-12-31.

- The purpose is that a user of Day 41 needs no second archive manager for everyday use.
- RAR stays with RARLAB's `rar`. The rest uses free programs from the distribution:
  libarchive (BSD) and `7z` (package `7zip`, LGPL). Neither is part of Day 41.

| Format | Read by | Create | Change |
|---|---|---|---|
| ZIP | libarchive; volumes by `7z` | yes, AES-256; volumes by `7z` | add, delete, rename, comment |
| TAR, and TAR with GZ, BZ2, XZ, ZST | libarchive | yes | add, delete, rename |
| TAR with LZ4, LZMA, LZ, Z; single packed files; ISO, CAB, LZH, CPIO, DEB, RPM, XAR | libarchive | no | no |
| 7z, also encrypted | `7z` | yes, AES-256, also volumes | add, delete, rename |
| ARJ; 7z and ZIP volume sets | `7z` | see "Volumes" | no |

- `backends/router.py` asks each backend by the content of the file, RAR first, then
  `7z`, which knows volumes by their name. The window asks what can be done with the format of the open archive.
- ACE is left out: no free program that unpacks it was known to us.

## What has been tried of CAB, LZH and DEB

`tests/integration/test_format_samples.py`, with libarchive 3.8.7: list, extract, Find by
name, the counts in Info, and names that try to leave the destination. 7-Zip 26.06 also
accepts the ordinary samples.

- **DEB**: samples written by hand and by GNU `ar` 2.46.1, not by `dpkg-deb`. It is listed
  as `AR`, and shows its outer members: `debian-binary`, `control.tar.*`, `data.tar.*`.
  Day 41 does not look inside the inner tars. WinRAR does not open DEB at all, and the
  members can be extracted and opened.
- **CAB**: hand-built, stored (no compression). No CAB writer was at hand. MSZIP, LZX and
  Quantum data are not tried.
- **LZH**: hand-built, `-lh0-` (stored), header level 0, shown as `LHA`. No LZH writer was
  at hand. `-lh5-` and other compressed methods, header levels 1 and 2, and names in
  Japanese or Western code pages are not tried.
## Volumes

- Written: 7z sets `name.7z.001`, … and ZIP sets `name.zip.001`, …, both by
  `7z -v<bytes>b`. ZIP gets `-mem=AES256` with a password (7z's default is ZipCrypto).
  Neither libarchive nor 7z writes WinRAR's `.z01` scheme. Without `7z`, ZIP volumes
  are refused.
- Nothing is written if a file `name.<format>.NNN` is already there. Volumes take no
  ZIP comment and no "no paths".
- Read: `.001` sets, and split ZIP sets `name.z01`, …, `name.zip` as made by Info-ZIP
  `zip -s` (tested). Sets made by WinRAR are **not verified**. A `.zip` counts as split
  when its own end record says so, not because a `.z01` lies beside it.
- Opening a later volume starts from `.001`, or from the `.zip` of a split ZIP. A gap
  in the names is reported as the missing volume; lacking last `.NNN` files cannot be
  told from the names. Deleting after extraction removes exactly the files of the set.

## libarchive runs in a process of its own

- `backends/libarchive/worker.py` is started with `python -I -S`. It gets one JSON
  request on stdin, passwords included, and answers in JSON lines.
- It is confined with Landlock (ADR 0010). Reading an archive, it can read system files
  and that one archive, and write only to Day 41's private folder.
- Names are the same in the list and when extracting, since one program does both.
  A name is never taken from text that a newline could forge.
- libarchive's filters that start other programs are not enabled.
- libarchive ignores the checksum of GZIP. Python's `gzip`, `bz2`, `lzma` and, where it
  exists, `compression.zstd` unpack those, and the end of the file is read as well.
- libarchive refuses `..`, absolute names and going through links. After that the same
  staging as for RAR applies (ADR 0005).

## Changing a ZIP

- A new ZIP is written beside the old one. Parts that stay are copied packed as they
  are, also encrypted ones; no password is needed and nothing is packed again.
- The result is listed and must hold exactly what was asked for, or it is discarded.

## Editing 7z and TAR

As for RAR and ZIP, the original is not touched until the changed archive has been made in a
private folder beside it, listed, found to hold what was asked for, and tested. The
comparisons are shared (`backends/shared/rewrite.py`). Neither format has a comment.

### 7z

- `7z d`, `7z rn` and `7z a` work on a private copy. Names to delete or add are given in a list
  file (`-i@`), names to rename after `--`.
- Size, checksum, time and attributes of every entry that was not edited must be unchanged.
  The checksum of an encrypted entry is not compared; `7z t` verifies it.
- `d` and `rn` are given no `-p`: 7z asks for the password when it needs it and keeps the
  encryption. `a` gets `-p` only when new files are to be encrypted, and `-mhe=on` when the
  names were encrypted.
- Testing an archive with encrypted contents needs the password, so every edit of one does.
  An archive whose files have different passwords cannot be changed.
- Deleting from a solid block makes 7z unpack and pack the rest of it again. The compression
  method and settings of that block may then differ from before.
- Files added into a folder of the archive, and files chosen singly by an update mode, are
  first copied into the private folder under their stored names.

### TAR

- The worker (`rewrite`) reads every entry and hands libarchive's own entry to a pax writer
  behind the same compression filter, so mode, owner and group with their names, times,
  symbolic and hard links, device numbers, extended attributes and access lists are passed on.
  Holes of sparse files are kept. New files are added at the end, without an owner.
  Tests compare mode, owner, group and their names, times, symbolic and hard links, one
  extended attribute and the content of a sparse file. Device numbers, access lists and the
  layout of holes are passed on the same way but not tested.
- The compression level is the default of the filter; when files are added, the level chosen
  in the dialog. XZ and ZST use all processors, which can change the packed bytes.
- Not kept: the byte-for-byte form (the result is pax, also from GNU and ustar archives),
  global pax headers such as the commit id of `git archive`, anything after the end-of-archive
  marker, and what libarchive does not read into an entry.
- A hard link has no content of its own, so what it leads to cannot be removed or replaced
  without it.
- An entry that cannot be read fails the whole edit.

## Rules for `7z`

- `-spd` turns off wildcards. `--` ends the switches. Passwords go through stdin.
- When reading, never pass a bare `-p`: it means an empty password. 7z asks by itself.
- It keeps files that failed their checksum; we remove them unless asked not to.

## Limits

- Extraction stops with `LIMIT`, and what was unpacked is removed, when it would take
  more than the free space of the staging folder less a reserve (256 MiB, or a tenth of
  the free space when that is less), or make more than a
  million files and folders. `-limd` gives `rar` the whole free space; the reserve is
  small so that the two stay comparable.
- The libarchive worker counts what it writes, not what the headers claim, and stops
  before the block that would pass the limit. View, Copy and Find extract the same way,
  except that Find reads a single packed file (`.gz`, `.bz2`, `.xz`, `.zst`) of at most 16 MiB
  in the process with the standard library, capped at 256 MiB unpacked (`core/quickread.py`).
- `7z` has no such switch. Day 41 looks at the free space every 0.1 s, counts the files
  now and then, checks both once more when `7z` is done, and stops `7z` at a limit. This
  is approximate: other writers on the same disk count too, and a fast write can overshoot.
- Opening an ISO, DEB, RPM, JAR or office file from the list starts its own program.
  "Open archive" and the address field show what is inside.
- Names in old ZIP files without the UTF-8 mark are read as UTF-8 if valid, else as DOS
  code page 437. That is right for å, ä and ö from Swedish Windows, not for Cyrillic.
  Another code page can be chosen (ADR 0013).
- ZIP keeps times in whole seconds. Encrypted ZIP files show their names.
- TAR has no checksums for contents, so damage there goes unnoticed.
- TAR files store neither the user's name nor extended attributes, and none are restored.
- `7z` replaces control characters in names. Such a file can be extracted with the whole
  archive, but not alone.
- With volume sets, `7z` may read the other files in the folder.
