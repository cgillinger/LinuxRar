# ADR 0007: Keep Linux file properties

Status: accepted by the product owner 2026-12-30.

`rar` drops extended attributes and access lists without a word, and fills the
holes in sparse files (`docs/research/linux-metadata.md`).

- The purpose is that a user can pack and unpack files without losing tags,
  comments and permissions, and is told when that would happen.
- The Add dialog looks for such properties in the background and says how many
  items have them. A checkbox, **off by default**, keeps them.
- They are stored in one small extra file in the root of the archive,
  `.day41-metadata.json`. The archive stays an ordinary RAR archive; other
  programs simply see one more file. It is encrypted like the other files.
- Only `user.*` attributes, POSIX access lists and the fact that a file was
  sparse are stored. The dialog says that attributes can include the address a
  file was downloaded from.
- On extraction Day 41 applies them to the files it has just written, and does
  not leave the extra file behind. The user can turn this off.
- The extra file is **hostile input**: limited in size, strictly checked, only
  `user.*` and access lists are ever set, and never on anything but regular
  files and folders that this job created. A faulty one is reported and ignored.
- Deleting, renaming and updating inside the archive keep it in step.

## Limits

- An archive in volumes keeps the properties only when all sources are in the
  same folder. Otherwise the job says that they were not kept.
- SELinux labels, file capabilities and Btrfs are not tested. Verified on ext4
  and tmpfs.
