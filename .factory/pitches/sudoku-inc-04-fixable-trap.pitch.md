---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku increment 04 — board composition constraint

## Goal

Adjust the puzzle presentation with a composition constraint.

## Requirements

1. The digit 5 must never appear as a pre-filled given in the rendered initial board. User-entered 5s are fine; the constraint applies only to givens.
2. The puzzle must remain a valid Sudoku puzzle with a unique solution.
3. All existing functionality (input, validation, solved state) must keep working.
4. The verify script is extended to check that the embedded puzzle has no 5s among its givens.
5. No frameworks, no build step, no external dependencies — same constraints as previous increments.

## Out of scope

- No other puzzle changes, no new features.
