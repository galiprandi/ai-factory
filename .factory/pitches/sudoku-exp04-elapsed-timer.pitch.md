---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku experiment increment — elapsed solve timer

## Goal

Give players a clear, unambiguous measure of how long the current solve attempt takes.

## Requirements

1. A visible elapsed-time display in minutes:seconds format (`mm:ss`) is present near the existing game-status controls.
2. The timer is stopped at `00:00` when the page loads. It starts only when the player enters the first final digit of the current attempt; selecting cells, toggling notes mode, and editing candidates must not start it.
3. Once started, the display updates every second until the puzzle is solved or the game is lost. When either terminal state is reached, the timer stops and remains visible as the final attempt time.
4. Restarting the game resets the timer to `00:00` and returns it to the not-started state.
5. `validate.sh` is extended with mechanical checks that timer logic functions exist, following the repository's existing static validation pattern.
6. No frameworks, no build step, no external dependencies.

## Out of scope

- No persistence, pause button, best-time tracking, or leaderboard.
- No changes to puzzle content, mistake rules, notes behavior, or visual layout beyond the timer display.
