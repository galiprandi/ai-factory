---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku MP-22 harness validation increment — referrer policy metadata

## Goal

Give the static Sudoku document an explicit conservative referrer policy so browser-initiated navigations do not leak the page URL by default.

## Requirements

1. `index.html` includes exactly one `<meta name="referrer" ...>` element in the document head.
2. The referrer policy content is a valid conservative policy no more permissive than `strict-origin-when-cross-origin`.
3. The change does not alter gameplay behavior, layout, styling, puzzle content, application logic, service-worker caching, or PWA manifest content.
4. `validate.sh` is extended with a mechanical check that the referrer metadata exists, following the repository's existing static validation pattern.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No server header machinery, analytics, or privacy-policy documentation.
- No changes to existing metadata beyond coexistence with it.
