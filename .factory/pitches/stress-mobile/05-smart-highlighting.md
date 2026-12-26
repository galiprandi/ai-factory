# Feature: smart highlighting aids

## Context

Medium-to-expert players rely on visual scanning aids in quality sudoku apps. Today the board is visually flat: no relationship highlighting. Scanning an expert puzzle unaided on a small screen is eye-straining.

## What to build

1. **Peer highlighting**: when a cell is selected, its row, column, and 3x3 box receive a subtle background highlight.
2. **Same-number highlighting**: when the selected cell contains a digit (given or entry), all cells with the same digit highlight more strongly — including candidate notes of that digit in other cells getting a subtle tint (builder judgment whether note-highlighting is viable without clutter; if implemented it must be subtle).
3. **Conflict highlighting**: duplicate digits in the same row/column/box (whether givens or user entries) highlight in a warning color immediately when they occur — not just on mistake entry. This is informational, independent of the existing mistake counting.
4. **Selection visibility**: the selected cell itself must remain clearly distinct from all highlight types.
5. **Performance**: highlighting updates must be instant on a mid-range phone — no layout thrashing; prefer class toggling over inline style churn.
6. **Restraint**: highlight colors must be subtle and consistent with the existing minimal light theme — scanning aids, not a rainbow. Everything derived from the existing palette family.

## Acceptance criteria

- Every highlight type demonstrably correct in all combinations (selected given, selected entry, selected empty).
- Conflicts visible the moment a duplicate entry happens.
- validate.sh extended with mechanical checks where feasible (class wiring, no inline style blobs).
- No regression: notes mode, mistake counting, pad input all unaffected.

## Explicitly out of scope

- No dark mode (highlight colors for dark mode will be adapted when dark mode lands — do not preemptively design for it). No animations beyond trivial transitions. No settings to disable highlights — they are always on.
