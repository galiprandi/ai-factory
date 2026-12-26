# Feature: unique-solution puzzle generator with difficulty calibration

## Context

The Sudoku PWA currently ships exactly one hardcoded puzzle (SUDOKU_PUZZLE/SUDOKU_SOLUTION in puzzle.js). Players get one game, ever. Every serious sudoku app generates unlimited puzzles. This feature is the foundation everything else builds on.

## What to build

A client-side puzzle generator in pure JavaScript (no backend, no dependencies) that produces valid Sudoku puzzles with a guaranteed unique solution, parameterized by difficulty.

Required behavior:

1. **Generator logic** (new module, e.g. generator.js): produces a complete valid solution grid, then removes cells to create a puzzle with exactly one solution. Uniqueness must be verified by an actual solver check (backtracking solver counting solutions up to 2), not assumed.
2. **Difficulty levels** — four, calibrated primarily by number of givens:
   - Easy: 40-45 givens
   - Medium: 32-36 givens
   - Hard: 28-31 givens
   - Expert: 24-27 givens
   The generator must hit the band for the requested difficulty. Within those bands the builder may refine using removal-ordering or technique-based heuristics, but givens-count bands are the contract.
3. **Seeded randomness**: the generator accepts an optional numeric seed so tests are deterministic. Unseeded use seeds from crypto or Date.now.
4. **Performance**: generation must complete in under 2 seconds on a mid-range phone for any difficulty. If expert-level generation is slower, iterate efficiently rather than blocking.
5. **API**: a function like generatePuzzle(difficulty, seed) returning { puzzle, solution, difficulty, seed } in the same grid format the game already uses.

## Acceptance criteria

- verify.js or a new test module verifies: 100 generated puzzles per difficulty all have exactly one solution, correct givens-count band, valid solution grids.
- validate.sh extended to run these generator tests (fast subset, not 400 full generations if too slow — builder judgment, but uniqueness checks must be meaningful).
- puzzle.js may keep the classic puzzle as fallback/test fixture but the game is NOT yet rewired to use the generator (that is the next feature — scope discipline).

## Explicitly out of scope

- No UI changes. No wiring into the game flow. No difficulty selection interface. Pure generation logic plus tests.
