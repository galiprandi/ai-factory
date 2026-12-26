# Feature: game state persistence across sessions

## Context

Mobile players constantly switch apps, get calls, close the browser. Today any interruption loses the entire game — unacceptable for a 15-minute expert puzzle. The game now has difficulty selection and new-game flow.

## What to build

1. **Automatic save**: the complete game state persists to localStorage on every meaningful change — puzzle (or generator seed+difficulty, builder's choice of representation), user entries, notes/candidates, mistake count, elapsed time, difficulty, game status.
2. **Automatic restore**: loading the page with a saved in-progress game restores exactly where the player left — same board, same notes, same mistakes, timer resuming from saved elapsed time (not counting time while away — the timer measures active solve time; time passing while the page is closed does not count).
3. **Lifecycle hygiene**: winning or losing clears the saved state (a finished game does not resurrect). Starting a new game overwrites. Corrupt or schema-mismatched saved data is discarded silently and a fresh Easy game starts — never crash, never trap the user.
4. **Versioned schema**: the saved payload carries a schema version so future changes can invalidate old saves cleanly.
5. **Timer semantics precision**: while the page is hidden/closed, time must not accumulate. Visible-active solving time only.

## Acceptance criteria

- Play half a game with notes and mistakes, close the tab, reopen: everything restored exactly, timer resumes correctly excluding away time.
- Win or lose, reload: no resurrection of finished games.
- validate.sh extended with mechanical checks for the persistence layer (save/load round-trip test in node where feasible).
- Private-browsing/storage-disabled environments must degrade gracefully (game still fully playable, just not persisted — no errors thrown).

## Explicitly out of scope

- No multi-game slots. No cloud sync. No statistics (separate feature). No undo history persistence (undo is a separate feature and its history does not need to survive reload).
