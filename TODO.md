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
- Password help in the Add dialog: a button that makes a strong password of random
  words, and a warning, never a block, when a password is easy to guess. Say next
  to the button that a lost password cannot be recovered.

Open questions
- Extracting into a folder the user has replaced with a link; today it is left alone and reported
- Real Wayland desktop and drag and drop are not verified
