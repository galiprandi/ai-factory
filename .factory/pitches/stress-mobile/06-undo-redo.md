# Feature: unlimited undo and redo

## Context

Quality sudoku apps (Andoku, Brainium) offer unlimited undo/redo. Expert players experiment with chains of reasoning and need to walk back mistakes or explorations. Today a wrong entry is permanent except for manual erasing — and correcting note cascades by hand is painful.

## What to build

1. **Move history**: every state-changing player action is recorded — digit entries, erases, note toggles (individual notes changes), and bulk notes operations if they exist.
2. **Undo/redo controls**: visible buttons (touch-friendly) plus keyboard shortcuts (Ctrl+Z / Ctrl+Y or Ctrl+Shift+Z). Buttons disable appropriately at history bounds.
3. **Correct reversal**: undoing restores exact prior cell state including notes exactly as they were. Redo reapplies. New player actions after undoing invalidate the redo stack (standard semantics).
4. **Scope of history**: history covers one game — starting a new game clears it. History does NOT need to persist across page reloads (simplification explicitly accepted).
5. **Mistake-counter interaction**: undoing a wrong entry does NOT refund the mistake count — mistakes are a permanent record of the game (this matches most serious sudoku apps' hardcore semantics and keeps the 3-strike rule meaningful). Document this decision in the UI help/instructions.

## Acceptance criteria

- Complex sequence test: enter digits, toggle notes, erase, undo 10 steps, redo 5, new entry (redo cleared) — all states exact.
- validate.sh extended with logic-level tests of the history mechanism where feasible.
- Touch and keyboard paths both fully work.

## Explicitly out of scope

- No persistence of history across reloads. No undo of game-level actions (new game, difficulty change). No visual history browser.
