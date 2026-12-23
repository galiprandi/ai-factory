---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku experiment increment — document metadata description

## Goal

Give the Sudoku page a concise machine-readable document description so browser tabs, sharing previews, and search/indexing surfaces identify the application accurately.

## Requirements

1. `index.html` includes exactly one `<meta name="description" ...>` element in the document head.
2. The description text clearly identifies the application as a browser-playable Sudoku game.
3. The change does not alter gameplay behavior, layout, styling, puzzle content, or application logic.
4. `validate.sh` is extended with a mechanical check that the metadata description exists, following the repository's existing static validation pattern.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No social-card/Open Graph metadata beyond the single standard description element.
- No visual design changes.
- No changes to service-worker caching or PWA manifest content.
