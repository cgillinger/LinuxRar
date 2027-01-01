# When something goes wrong

## RAR is missing

A notice says that the rar engine was not found. Choose Help → Get RAR, or the button in the notice. See [RAR and your license](rar-engine.md).

## RAR is old

If your `rar` is older than version 7.30, Day 41 warns you when it starts. Version 7.30 fixes a security problem where files could be written outside the destination folder. Please update.

## Another format does not open

7z needs the package `7zip`, and several other formats need `libarchive`. Install them with your distribution's package tool.

## A damaged archive

Try **Repair** if it is a RAR archive. When extracting, "Keep broken files" saves what can be saved. See [Volumes and recovery](volumes.md).

## Writing fails

Check that there is free space and that you may write in the folder.

## Where files go

Extracted files go to the destination you chose. With Extract without confirmation, that is a folder named after the archive, beside it. Repaired archives are new copies in the folder you chose.

## Reporting a problem

Open an issue on [GitHub](https://github.com/cgillinger/day41/issues). Say what you did and what happened. If the notice has a **Details** button, copy the technical text and include it, after checking that it contains nothing private. Never attach a `rarreg.key` file, a password or a private archive.
