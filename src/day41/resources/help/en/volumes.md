# Volumes and recovery

## Creating volumes

RAR can split an archive into parts. In the Add window, give a size under "Split to volumes". The parts are usually named `name.part1.rar`, `name.part2.rar` and so on.

## Opening a set

Keep all parts in one folder. You can open, test or extract any of them: Day 41 starts from the first. If one is missing, it is named.

Old sets named `name.rar`, `name.r00`, `name.r01` can be opened too.

Split 7z and ZIP files (`name.7z.001`) can be opened, but Day 41 cannot create them.

## Recovery record

A recovery record is extra data inside a RAR archive that lets it be repaired. Add it when you create the archive, or later with **Protect archive from damage** (Alt+P).

## Repair

**Repair** (Alt+R) writes a new copy in a folder you choose; the original is not changed. A result window says what was saved. For a volume set, each volume is repaired from its own recovery record.

## Recovery volumes

These are extra `.rev` files, set on the Advanced tab when you create volumes. **Tools → Reconstruct missing volumes** uses them to rebuild parts that are missing or damaged. Reconstruction with the old style of names has not been verified.
