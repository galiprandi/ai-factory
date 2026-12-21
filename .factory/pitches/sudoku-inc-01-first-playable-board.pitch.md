---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku increment 01 — first playable static board

## Goal

Create the first increment of a Sudoku PWA: a static web application (no build tooling required — plain HTML/CSS/JS) that renders a valid 9x9 Sudoku board with a fixed puzzle, allows the user to enter digits into empty cells, validates entries against the puzzle solution, and shows a simple completion state when the puzzle is solved correctly.

## Requirements

1. `index.html`, `style.css`, `app.js` at the repository root — no framework, no build step, no external dependencies.
2. A fixed hardcoded valid Sudoku puzzle with a unique solution, with some cells pre-filled (givens) and clearly visually distinct from user-entered cells.
3. User can click/tap an empty cell and enter digits 1-9 (keyboard input is sufficient); wrong entries are visually indicated, correct entries accepted.
4. When the board is completely and correctly filled, a visible "solved" message appears.
5. Basic visual quality: centered layout, readable on desktop and mobile widths, no overlapping or broken grid lines.
6. A test or verification script (`verify.js` or similar, runnable with plain `node`) that checks the embedded puzzle is a valid Sudoku puzzle with a unique solution.

## Out of scope

- No PWA manifest/service worker yet (later increments).
- No difficulty selection, no puzzle generation, no timer, no hints.
- No tooling, frameworks, package.json dependencies, or CI.
