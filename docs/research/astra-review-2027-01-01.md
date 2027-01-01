# Astra's review of the plan, 2027-01-01

Advisor: gpt-6.3-astra through Codex CLI, reasoning high, read-only, given plan.md
(the draft plan), README, AGENTS.md, ADR 0003, the parity checklist and TODO.md.
It did not see the code. The question asked for gaps and order, cuts, risks in the
owner's six decisions, and conflicts with AGENTS.md or ADR 0003. What was adopted
is in TODO.md; the architect's deviations are listed at the end.

## 1. Missing or in the wrong order

- **Move installation from G to the front.** The README starts with an unsigned RPM and `sudo dnf`. That is the first obstacle for the stated audience. Verify graphical installation, signing, trust and updates on clean Fedora GNOME and KDE systems.
- **Add a first-run acceptance test.** Download the correct RARLAB package, install the engine, import an existing `rarreg.key`, confirm registration, restart. Cover cancelled downloads, wrong packages, invalid keys and offline use.
- **Move E immediately after installation.** Double-clicking an archive and right-clicking “Extract Here” are likely the first actual operations. Verify associations, default-app selection and all six menu commands on both desktops.
- **Restore the mixed-selection problem from TODO.** Selecting archives alongside ordinary files should still offer Add. Resolve duplicate and inconsistently ordered menus before dynamic labels.
- **Restore drag-out to the plan.** Windows users will try dragging an archived file into a folder. Investigate both desktops under Wayland early. If unreliable, document the limitation and make Copy/Paste discoverable.
- **Move the unpack-size limit from F before further extraction features.** Define limits for expanded bytes, file count and temporary storage. Cover viewing, copying, conversion and scanning as well as Extract.
- **Move legacy filename encoding from D to A.** A migrated collection of old Windows archives is an obvious first-use case. Preview decoded names before extraction and detect collisions.
- **Add multipart usability tests to A.** Open a middle volume, identify the first volume, explain missing parts by name and handle old numbering. Recovery alone does not cover ordinary extraction.
- **Restore omissions from stage 5.** Include list view, the comment pane and Ctrl+D. Give the existing archive filter a shortcut distinct from F3.
- **Carry unresolved TODO findings forward.** Especially the clipboard timeout, network filesystems, TAR metadata loss and destination replacement by a symlink.
- **Move manual acceptance protocols from G into every pass.** Include fresh installation, upgrades, English/Swedish, keyboard-only use and both desktops. The 24-hour total leaves little credible allowance for integration and failure testing.

## 2. Cut or reduce

- **C — Benchmark, compression estimate, Print and HTML reports:** defer until daily workflows are complete. Start with accurate file information and plain-text reports.
- **C — Wizard:** limit it to creating and extracting archives. Spend the initial effort on engine and license onboarding.
- **E — Dynamic Dolphin labels:** retain static labels unless a plugin also solves mixed selections and ordering. A native plugin adds packaging and maintenance work.
- **F — TAR rewriting and 7z editing:** separate these into later passes. Require preservation tests and safe replacement before allowing edits to existing archives.
- **B — Settings import/export and extensive toolbar customization:** defer. Preserve familiar defaults first. Keep themes explicitly deferred in the checklist.
- **A — Permanent deletion and post-extraction deletion:** low priority. Require explicit confirmation and suppress deletion after partial, skipped, failed or cancelled extraction.

## 3. Risks in the six decisions

1. **Absolute links:** keep the prohibition. Classify it as an intentional safety restriction, not a Linux impossibility. Explain skipped links in the extraction result.
2. **Session password:** define session lifetime, visible active state, explicit clearing and queued-job behaviour. Prevent accidental reuse when creating unrelated archives. Keep saved passwords deferred.
3. **ClamScan:** assign it a pass. Distinguish clean, infected, unavailable, outdated signatures, scan limits and scan failure. Never imply that unscanned encrypted contents are clean. Avoid automatic deletion.
4. **Linux SFX:** label the target platform clearly before creation. Windows recipients are a likely audience. Verify module availability and redistribution terms, and never execute an SFX to inspect or remove its stub.
5. **GNOME:** budget separately for Nautilus integration, packaging, version compatibility and sleep inhibition. Verify installation without asking users to identify their desktop. Test cancellation and release of inhibition.
6. **RAR switches:** check documented semantics and exercise the real engine. A missing switch establishes an engine limitation for that version. It does not establish Linux impossibility. Distinguish unsupported, unnecessary and unavailable.

## 4. Conflicts with AGENTS.md and ADR 0003

- **Opening “Done” paragraph:** stages 3 and 7 still contain unchecked items. Dolphin verification is partial. Replace blanket completion claims with item-level evidence.
- **Merge gate:** explicitly include `ruff format --check .` and `DAY41_RAR` with the real engine. Report skips separately. Require real samples for each claimed non-RAR capability.
- **G — ADR status:** record “tried by the product owner” only after actual owner testing. Keep automated testing, manual verification and owner acceptance separate.
- **B/D — History, settings export and error logs:** exclude passwords and license material throughout. Provide history clearing and avoid retaining sensitive archive names unnecessarily.
- **C/E/F — Hostile names:** require safe argument handling, escaped HTML reports, confined temporary extraction and tests for traversal, symlink replacement and filename collisions.
- **B — F4:** ADR 0003 assigns it to the address list. Preserve that behaviour and use Ctrl+D for the disk list.
- **B/C/D — Familiarity:** retain ADR toolbar order as the resettable default, preserve shortcuts and menu mnemonics, write original help and expose commands only once they work.
- **A — “Ask before overwrite”:** distinguish Add's update policy from Extract's existing overwrite policy in both wording and tests.

## What the architect did not follow, and why

- Cuts in section 2 became reordering, not removal: the product goal is every WinRAR
  function, so Benchmark, Print, HTML reports, toolbar choice and settings export
  are last, not gone.
- SFX stays Linux-only. Windows modules raise a licensing question with RARLAB that
  the owner has not opened; the target platform is labelled as Astra asks.
- Dynamic Dolphin labels stay planned, but only as part of a KIO plugin that also
  fixes mixed selections and menu order, as Astra conditions it.
