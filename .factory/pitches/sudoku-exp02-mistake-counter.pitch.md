---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku experiment increment — mistake counter

## Goal

Add error pressure to the game: track mistakes and end the game after too many.

## Requirements

1. Every wrong digit entry increments a visible mistake counter (max 3 displayed as e.g. "Mistakes: 1/3").
2. At 3 mistakes the game enters a lost state: board input disabled, visible game-over message, and a restart action that resets the board.
3. The counter resets on restart.
4. validate.sh extended to check the mistake-limit constant exists and equals 3.
5. No frameworks, no build step, no external dependencies.

## Out of scope

- No difficulty-dependent limits, no persistence of mistake count across reloads.
