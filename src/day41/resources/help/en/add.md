# Adding to archives

Select files or folders and press **Add** (Alt+A). The window has these tabs:

- **General**: archive name, format, compression method, dictionary size, volume size, update mode, solid archive, recovery record, test, lock, keep Linux tags and permissions, and delete files after archiving. The Profiles button saves and applies settings.
- **Advanced**: password, recovery volumes, how links and owners are stored, threads and long range search.
- **Options**: how files are deleted after archiving, and RAR's quick open information, BLAKE2 checksums and identical files as references.
- **Files**: files to exclude, files to store without compression, how paths are stored, and one archive per file.
- **Backup**: name the archive by date, and keep previous file versions.
- **Time**: which file times are stored, and filtering by date.
- **Comment**: a comment for the archive.

Choices that the format does not have cannot be used.

## Update modes

These matter when the archive exists already:

- Add and replace files
- Add and update files: newer and missing files
- Freshen existing files only
- Ask before overwrite: replace all, skip all or choose
- Skip existing files
- Synchronize archive contents: files that are no longer among those you add are removed

## Long range search

RAR can look for repeated data far apart in large files. Leave it on Automatic unless you have a reason to change it.

## Inside an archive

Press Add in an open archive, or drag files from your file manager onto the window.
