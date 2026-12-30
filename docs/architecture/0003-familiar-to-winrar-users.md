# ADR 0003: A WinRAR user finds their way at once

Status: accepted 2026-12-30 (product owner's requirement).

## Decision
Someone who has used WinRAR should recognise the window, the words, the order
of things and the keyboard shortcuts. We match how it works, and draw our own
artwork: no WinRAR icons, logos, themes or copied help text.

Source for the behaviour below: WinRAR's help file (a public mirror, partly of
an older version) and a screenshot from the product owner.

## Window
- Menus: File, Commands, Tools, Favorites, Options, Help.
- Toolbar below the menus, large icons with text under them. Order: Add,
  Extract To, Test, View, Delete, Find, Wizard, Info, then a separator and Repair.
- Toolbar icons are colourful and use familiar metaphors (binoculars for Find,
  first-aid box for Repair, open book for View), all drawn by us.
- Below the toolbar: a small Up button, then the address field.
- The window has two modes in the same list. File management mode shows a disk
  folder; archive management mode shows an archive's contents. Opening an
  archive from the list enters it, like a folder.
- First row is `..`, which goes to the parent. In an archive's root it closes
  the archive and returns to the folder that contains it.
- Columns: Name, Size, Packed, Type, Modified, Checksum. Packed and Checksum
  only appear in archive mode.
- An encrypted file's name is followed by an asterisk.
- Status bar: selection or current operation in the middle; number and size of
  files in the current folder to the right.
- Optional folder tree to the left (Ctrl+T), archive comment to the right.

## Shortcuts
Add Alt+A, Extract To Alt+E, Test Alt+T, View Alt+V, Delete Del, Rename F2,
Extract without confirmation Alt+W, Comment Alt+M, Protect Alt+P, Lock Alt+L,
Repair Alt+R, SFX Alt+X, Find F3, Info Alt+I, Convert Alt+Q, Report Alt+G,
Benchmark Alt+B, Open Ctrl+O, Default password Ctrl+P, Select all Ctrl+A,
Settings Ctrl+S, Add to favorites Ctrl+F, Quit Ctrl+W.
Up: Backspace or Ctrl+PgUp. Enter: Enter or Ctrl+PgDn. Address list: F4.
Space and Insert mark a file and move down. Numpad +, - and * select by mask,
deselect by mask and invert. Menu mnemonics must not take these Alt shortcuts.

With nothing selected, Extract and Test apply to the whole archive.

## Dialogs (later stages)
- Add: tabs General, Advanced, Options, Files, Backup, Time, Comment. General
  holds archive name, profiles, format, compression method (Store, Fastest,
  Fast, Normal, Good, Best), dictionary size, volume size, update mode.
- Extract: destination path with a folder tree, update mode, overwrite mode
  (ask, overwrite, skip, rename) and miscellaneous options.

- Progress: title "Creating archive <name>", current action and file with its
  own percentage and bar, then elapsed time, time left, compression ratio and
  processed share with a total bar. Buttons Background, Pause, Cancel, Mode,
  Help. Time left is an estimate and is labelled as one.

## Where we differ
- A command is shown only once it works.
- Windows-only functions are left out.
- Back and forward (Alt+arrows) are kept as extras in the menus.
