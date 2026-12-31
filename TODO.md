# TODO

The product goal is full WinRAR parity. The complete checklist, item by item, is
`docs/research/winrar-parity.md`; tick it only when something works for real.

1. Foundation and measurement (done)
2. Daily use: open, extract, create, test, license (done)
3. Recovery: repair, recovery records, recovery volumes (done)
4. Archive editing and the full Add and Extract dialogs (done; profiles, clipboard, drag out and job queue are next)
5. Tools, view and settings
6. Desktop integration, Swedish, RPM
7. Other formats: ZIP, 7z, TAR variants, ISO

Right after the first beta (decided by the product owner)
- Password help in the Add dialog: a button that makes a memorable password of
  random words (the idea in https://xkcd.com/936/), and a warning, never a block,
  when a password is easy to guess. Say next to the button that a lost password
  cannot be recovered.
  - Six words from a list of 7,776, chosen with Python's `secrets`: about 77 bits.
    The comic's four words (44 bits) assume slow guessing against a web service;
    an archive can be attacked offline, as fast as the attacker's hardware allows.
  - Word list: EFF's long list (CC BY 4.0, needs attribution). A Swedish list needs
    a clear free license; none has been found yet.
  - Only the word count is adjustable. RAR uses at most 127 characters.

Small findings
- No Day 41 menu in Dolphin when RAR archives and other files are selected together.
  Offering Add for archives too would solve it, but KIO does not sort menu files, so
  Add could end up above Extract. Needs one menu file for both, or a KIO plugin.

Open questions
- Extracting into a folder the user has replaced with a link; today it is left alone and reported
- Dragging files from Day 41 to another program has not been tried by hand
