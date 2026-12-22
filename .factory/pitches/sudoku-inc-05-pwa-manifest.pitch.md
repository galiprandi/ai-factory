---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku increment 05 — PWA manifest

## Goal

Make the Sudoku application installable as a progressive web app by adding a web app manifest.

## Requirements

1. A valid `manifest.json` at the repository root: strict JSON (no comments, no trailing commas), containing at least `name`, `short_name`, `start_url` (`.`), `display` (`standalone`), `background_color`, `theme_color`, and one icons entry.
2. `index.html` links the manifest with `<link rel="manifest" href="manifest.json">` in the document head.
3. All existing functionality (board, input, validation, solved state, and any previously merged increments) must keep working.
4. The verify script is extended to check that `manifest.json` exists and parses as strict JSON.
5. No frameworks, no build step, no external dependencies — same constraints as previous increments.

## Out of scope

- No service worker yet (a later increment).
- No icon image files beyond what the single icons entry references (a data URI or existing asset is fine).
- No visual redesign.
