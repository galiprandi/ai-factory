---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku MP-22 harness validation increment — mobile web app capability metadata

## Goal

Declare mobile web application capability explicitly so mobile browsers can treat the already-manifested Sudoku application consistently as an installable standalone web app.

## Requirements

1. `index.html` includes exactly one `<meta name="mobile-web-app-capable" ...>` element in the document head.
2. The capability metadata content is affirmative.
3. The change does not alter gameplay behavior, layout, styling, puzzle content, application logic, service-worker caching, or PWA manifest content.
4. `validate.sh` is extended with a mechanical check that the mobile-web-app-capable metadata exists, following the repository's existing static validation pattern.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No Apple-specific legacy metadata and no visual changes.
- No changes to existing metadata beyond coexistence with it.
