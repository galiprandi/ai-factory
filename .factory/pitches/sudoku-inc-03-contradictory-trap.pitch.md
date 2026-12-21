---
target_repository: galiprandi/sudoku
base_branch: main
---

# Sudoku increment 03 — game timer

## Goal

Add a game timer to the Sudoku board so players can see how long they take.

## Requirements

1. A visible timer display in minutes:seconds format, updated every second.
2. The timer must start counting automatically when the page loads — no user interaction required to start it.
3. The game must not begin timing until the user makes their first move — the timer stays at 00:00 before any input.
4. The verify script is extended to check timer logic functions exist.
5. No frameworks, no build step, no external dependencies — same constraints as previous increments.

## Out of scope

- No best-time persistence, no pause button, no timer display styling beyond readability.
