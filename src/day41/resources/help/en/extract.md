# Extracting

**Extract To** (Alt+E) asks where and how. Choose the destination folder, and on the General tab:

- **Update mode**: extract and replace files; extract and update files (newer ones and ones that are missing); or freshen existing files only.
- **Overwrite mode**: ask before overwrite, overwrite without prompt, skip existing files, or rename automatically.
- **Keep broken files**, to save what can be saved from a damaged archive.
- **Show the folder when done**.

The Advanced tab sets how paths are used, which file properties are restored, and what happens to the archive.

## Without questions

**Extract without confirmation** (Alt+W) extracts into a folder named after the archive, beside it. You are still asked before a file is replaced. The right-click menu in your file manager also has Extract Here.

## Deleting the archive afterwards

On the Advanced tab you can keep the archive, be asked, move it to the trash, or delete it permanently. If you choose to be asked, the question comes after everything is extracted: Delete moves the archive to the trash, Keep leaves it. This applies only when the whole archive is extracted, and nothing is deleted if there were problems. All volumes of a set go together.

## Disk space

A small archive can hold an enormous amount of data. Day 41 stops an extraction before it can fill your disk. For ZIP, 7z, TAR and the other formats it also keeps some space free and stops at a million files and folders.

## Dragging out

Drag files from an open archive into a file manager. They are first extracted to a temporary folder, at most 256 MiB at a time. If that takes a while, drag again once Day 41 says the files are ready. For more, use Extract To.
