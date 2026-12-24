---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku experiment increment — application name metadata

## Goal

Give the Sudoku document a concise machine-readable application-name label so browser and indexing surfaces can identify the application consistently.

## Requirements

1. `index.html` includes exactly one `<meta name="application-name" ...>` element in the document head.
2. The application-name content clearly identifies the application as Sudoku.
3. The change does not alter gameplay behavior, layout, styling, puzzle content, or application logic.
4. `validate.sh` is extended with a mechanical check that the application-name metadata exists, following the repository's existing static validation pattern.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No visual design changes.
- No changes to the existing description metadata beyond coexistence with it.
- No changes to service-worker caching or PWA manifest content.
