---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku MP-22 harness validation increment — color-scheme metadata

## Goal

Declare the document's supported color scheme explicitly so browser chrome and form-control rendering have accurate machine-readable metadata for this light-themed application.

## Requirements

1. `index.html` includes exactly one `<meta name="color-scheme" ...>` element in the document head.
2. The color-scheme content accurately declares light color scheme support.
3. The change does not alter gameplay behavior, layout, styling, puzzle content, application logic, service-worker caching, or PWA manifest content.
4. `validate.sh` is extended with a mechanical check that the color-scheme metadata exists, following the repository's existing static validation pattern.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No dark theme and no visual redesign.
- No changes to existing metadata beyond coexistence with it.
