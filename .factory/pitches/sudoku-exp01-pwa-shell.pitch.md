---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku experiment increment — PWA shell

## Goal

Turn the Sudoku web app into an installable offline-capable PWA.

## Requirements

1. A web app manifest (name, icons, display standalone, theme colors) linked from index.html.
2. A service worker that precaches the app shell (html/css/js) so the game loads fully offline after first visit.
3. Icons: at least one valid PNG icon (generated or hand-authored, simple is fine).
4. validate.sh extended to check manifest validity (parseable JSON, required fields) and service worker existence.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No push notifications, no background sync, no install prompts customization.
