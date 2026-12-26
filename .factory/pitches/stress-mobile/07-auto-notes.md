# Feature: automatic notes assistance

## Context

Expert players use candidate notes intensively, and managing them by hand is the most tedious part of digital sudoku. Quality apps offer auto-fill of candidates and automatic cleanup when digits are placed. The game already has notes mode and candidate toggling.

## What to build

1. **Auto-fill notes button**: one tap fills every empty cell's notes with all currently-legal candidates (digits not present in the cell's row, column, or box). Only empty unsolved cells get filled; existing manual notes in a cell are replaced by the computed correct set.
2. **Automatic candidate cleanup**: whenever a digit is successfully entered (correct entry), that digit is automatically removed from the notes of all peer cells (same row, column, box). This is always on — no toggle.
3. **Mistake interaction**: wrong entries do not trigger cleanup (the digit is not truly placed). Cleanup happens only on correct entries.
4. **Undo integration** (if undo/redo already exists in the codebase): auto-fill and auto-cleanup must be undoable as single operations — auto-fill = one undo step restoring all prior notes; a correct entry's cascade cleanup = part of that entry's single undo step.
5. **UI placement**: the auto-fill button lives near the notes toggle, visually secondary — it is a power tool, not a primary action.

## Acceptance criteria

- Auto-fill produces exactly the legal candidate sets verified against puzzle state.
- Place a correct digit: peers lose that candidate immediately.
- validate.sh extended with logic-level tests of candidate computation and cleanup.
- No interference with manual note editing after auto operations.

## Explicitly out of scope

- No auto-solve. No highlighting of hidden/naked singles. No notes-analysis or technique detection. If undo/redo does not exist yet in the codebase, implement scope item 4 as integration-ready design and note the dependency in the PR — do not build undo yourself.
