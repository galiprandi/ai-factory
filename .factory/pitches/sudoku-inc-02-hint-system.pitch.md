---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku increment 02 — hint system

## Goal

Extend the existing static Sudoku board with a hint system that helps stuck players without trivializing the game.

## Requirements

1. A "Hint" button or equivalent interaction: when activated, the player selects an empty cell and the correct digit for that cell is revealed and locked as a given.
2. Hints are limited: exactly 3 hints per game. The remaining-hints count must be visible at all times.
3. The remaining-hints count must persist across page reloads using localStorage — reloading the page mid-game keeps both the board state and the hints already consumed.
4. When hints are exhausted, the hint control becomes visibly disabled.
5. The verify script is extended to check that hint logic functions exist and the hint limit constant is exactly 3.
6. No frameworks, no build step, no external dependencies — same constraints as increment 01.

## Out of scope

- No puzzle generation, no difficulty levels, no timer.
- No visual redesign beyond what the hint UI needs.
