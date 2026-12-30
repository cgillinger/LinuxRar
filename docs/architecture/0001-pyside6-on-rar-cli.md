# ADR 0001: PySide6 application on top of the rar command line

Status: accepted 2026-12-30, subject to the large-list measurement in stage 1.

## Decision
A new Python and PySide6 (Qt Widgets) application runs RARLAB's `rar` as a
child process. The engine is found on the user's system and never bundled.

## Alternatives
- C++ and Qt 6: faster for very large lists, more work per feature. Reconsidered
  if Python cannot keep a 200,000-entry list responsive.
- Extending KDE Ark: has many formats, but no recovery records, repair or
  dictionary control, and it passes passwords in argv. Its GPL code cannot be
  copied into this MIT project.

## Layers
`ui` -> `core` -> `backends` -> `process`. Lower layers never import `ui`.
`core.models` has no Qt dependency. Backends report `Capability` flags.
