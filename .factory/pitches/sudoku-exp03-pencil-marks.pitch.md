---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku experiment increment — pencil marks

## Goal

Let players annotate candidate digits in cells (pencil marks), a standard Sudoku solving aid.

## Requirements

1. A notes mode toggle: when active, digits entered into an empty cell become small corner annotations instead of final values; multiple candidates per cell allowed.
2. Toggling a candidate off removes it; entering a final digit clears the cell's candidates.
3. Candidates are visually distinct (small, corner-positioned) and never trigger mistake counting or validation.
4. validate.sh extended to check notes-mode logic functions exist.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No auto-candidate computation, no candidate highlighting, no persistence.
