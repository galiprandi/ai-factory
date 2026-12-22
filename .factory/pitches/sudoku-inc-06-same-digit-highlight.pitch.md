---
target_repository: galiprandi/sudoku
base_branch: main
---

# Pitch: Sudoku increment 06 — same-digit highlighting (MP-16/17 failure-path lifecycle)

Evidence-support increment for the MP-16/17 merger lifecycle. Small, mechanical,
feature-scoped change to the playable Sudoku board on galiprandi/sudoku.

## Requirements

1. When a board cell becomes selected (clicked, focused, or navigated to), every cell
   whose displayed digit equals the selected cell's displayed digit must receive the
   `cell--same-value` CSS class; all other cells must not carry it.
2. Empty cells and cells whose digit differs must never carry `cell--same-value`.
   Selecting a different cell updates the highlight to the newly selected digit.
3. `style.css` must style `.cell--same-value` with a visually distinct background
   (any color that differs from the default cell background).
4. All existing board behavior — rendering, givens, digit entry, correctness
   indication, solved-state messaging, and the PWA manifest wiring — must remain
   intact; no unrelated files may be modified.

## No-gos

- No new dependencies, frameworks, or build steps.
- No changes to verify.js, validate.sh, manifest.json, puzzle.js, or CI wiring.
- No visual redesign beyond the required `.cell--same-value` rule.

## Done criteria

- Selecting a given cell highlights all cells showing the same digit.
- Repository validation (`.github/workflows/validate.yml`) passes on the delivered branch.
- The change lands through the factory lifecycle: build, audit, merger verdict, merge.
