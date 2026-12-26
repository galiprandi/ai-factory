# Feature: smart highlighting aids — post-difficulty re-entry

## Context

Medium-to-expert players rely on visual scanning aids in quality sudoku apps. The current production board is visually flat: selecting a cell does not reveal its row, column, box, same-digit peers, or conflicts. Scanning an expert puzzle unaided on a small screen is eye-straining.

A prior smart-highlighting implementation passed semantic audit, but its branch had been created before difficulty selection merged and became a stale integration branch. This pitch is intentionally a fresh implementation against current `main`; do not continue, merge, rebase, or otherwise depend on that stale branch.

Current `main` already includes the puzzle generator, difficulty selection, new-game flow, touch number pad, notes mode, mistake counting, and timer behavior. Those behaviors are the baseline and must remain intact.

## What to build

1. **Peer highlighting**: when a cell is selected, its row, column, and 3x3 box receive a subtle background highlight.
2. **Same-number highlighting**: when the selected cell contains a digit (given or entry), all other cells with the same digit highlight more strongly. If candidate notes of that digit can be tinted without clutter, they may receive a very subtle treatment; otherwise leave notes visually unchanged.
3. **Conflict highlighting**: duplicate digits in the same row, column, or 3x3 box — whether givens or user entries — highlight in a warning color immediately when they occur. This is informational and independent of the existing mistake counting.
4. **Selection visibility**: the selected cell itself must remain clearly distinct from all highlight types.
5. **Performance**: highlighting updates must be instant on a mid-range phone. Prefer class toggling and simple render updates over inline style churn or layout-thrashing logic.
6. **Restraint**: highlight colors must be subtle and consistent with the existing minimal light theme. These are scanning aids, not a rainbow.

## Acceptance criteria

- Every highlight type is demonstrably correct for selected givens, selected user entries, and selected empty cells.
- Conflicts become visible immediately when a duplicate entry happens and disappear when the duplicate is corrected.
- Difficulty selection, puzzle generation, new-game confirmation/reset behavior, notes mode, mistake counting, timer behavior, and number-pad input continue to work without regression.
- `validate.sh` is extended with mechanical checks where feasible, especially class wiring and absence of inline-style blobs.
- The implementation is based on current `main` and does not reuse or depend on the prior stale smart-highlighting branch.

## Explicitly out of scope

- No dark mode. Highlight colors for dark mode will be adapted when dark mode lands; do not preemptively design for it.
- No animations beyond trivial transitions.
- No settings to disable highlights; they are always on.
- No changes to difficulty selection, puzzle generation, new-game flow, persistence, hints, undo/redo, automatic notes, or statistics beyond what is needed to integrate highlighting without regression.
