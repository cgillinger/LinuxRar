# Linux file properties in RAR archives

Measured 2026-12-30 with RAR 7.30 for Linux on tmpfs, one small set of files,
switches `-ow -oh -ol -tsp`.

| Property | Kept by `rar` |
|---|---|
| Permissions, modification time in nanoseconds | yes |
| Owner and group | stored with `-ow`; restoring another user's files not tested |
| Symbolic links, hard links | yes (`-ol`, `-oh`) |
| Extended attributes (`user.*`: tags, comments) | **no, without a warning** |
| Access control lists (ACL) | **no, without a warning** |
| Setuid bit | stored, not restored |
| Named pipes | **skipped, exit 0** |
| Holes in sparse files | no: 50 MB of nothing took 50 MB on disk after extraction |

GNU tar with `--xattrs --acls -S` kept tags, comments, ACL, the pipe and the holes.
Not tested: SELinux labels, file capabilities, Btrfs, ext4 and XFS.
