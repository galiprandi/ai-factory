# Feature: difficulty selection and new-game flow

## Context

The game currently boots directly into the single hardcoded puzzle with no way to start a new game or choose a challenge level. The puzzle generator (previous feature) exists in the codebase providing generatePuzzle(difficulty, seed).

## What to build

The game-flow layer that makes the generator playable:

1. **New game control**: a visible, touch-friendly "New game" button available at all times.
2. **Difficulty selection**: when starting a new game, the player chooses between Easy / Medium / Hard / Expert. Presentation is builder freedom (dialog, inline menu, segmented control) but must be usable one-handed on a phone screen — large touch targets, no hover-dependent interactions.
3. **Mid-game protection**: if a game is in progress (any user entry made, not won/lost), tapping New game asks for confirmation before discarding (simple native confirm is acceptable, styled dialog better).
4. **Wiring**: starting a new game generates a fresh puzzle at the chosen difficulty via the generator, resets board state, mistakes, notes, timer, and renders.
5. **Current difficulty visible**: the active difficulty label shows somewhere unobtrusive during play.
6. **First-load behavior**: a brand-new visitor lands directly in an Easy game (no empty states, no forced menu). The difficulty picker appears only when the user asks for a new game.

## Acceptance criteria

- Full flow works: load page (auto Easy game) → play → New game → pick Hard → fresh Hard puzzle loads clean.
- Timer, mistakes, notes all reset correctly. No state leaks between games.
- validate.sh updated: mechanical checks covering the new UI elements presence and wiring hooks.
- Everything works on a 360px-wide viewport without horizontal scroll.

## Explicitly out of scope

- No on-screen number pad (separate feature). No persistence across page reloads (separate feature). No statistics. Do not modify generator logic — consume it as-is; if generator defects are found, report them in the PR description rather than fixing in this scope.
