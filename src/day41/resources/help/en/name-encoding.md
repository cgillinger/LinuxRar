# Name encoding

Old archives sometimes show file names with strange characters, such as boxes or wrong letters. This happens when the names were stored in an old code page instead of Unicode. It is common with ZIP files made on old Windows or DOS computers, and with old RAR and TAR archives.

## Choosing a code page

Open the archive, then choose **Options → Name encoding**. Pick a code page, for example:

- CP437 for DOS in the US
- CP850 for DOS in Western Europe
- CP852 for DOS in Central Europe
- CP866 for DOS in Cyrillic
- Windows-1251 for Cyrillic Windows

Day 41 lists the archive again and the status bar says how the names are read. Try another code page if the result still looks wrong. "As stored" goes back.

## What to keep in mind

- The choice lasts while the archive is open and is used when you extract it. It is not saved.
- While a code page is chosen you cannot delete, rename or comment. Go back to "As stored" first.
- Newer RAR archives, 7z and ARJ store Unicode names. The choice does nothing for them.
- Names that cannot be read in the chosen code page make the listing fail, and the previous list stays.
- Find, Test and Repair use the names as stored.
- Old RAR4 support is limited: volume sets cannot be read this way.
