# Feature: on-screen number pad for touch play

## Context

The game currently requires a physical keyboard: the instructions say "type a digit from 1 to 9". On a phone — the primary device for a PWA sudoku — the game is essentially unplayable without summoning awkward workarounds. Every serious mobile sudoku has an on-screen pad.

## What to build

1. **On-screen number pad**: buttons 1-9 plus an erase button, always visible (or visible whenever a cell is selected — builder freedom, decide by what keeps the board large). Mobile-first: large touch targets (minimum 44px), comfortable one-handed play in portrait.
2. **Remaining-count badges**: each digit button shows how many of that digit remain to be placed (9 minus correctly placed count). When a digit is complete (9 correct placements), its button becomes visually disabled/inactive. Counts update live on every entry and erase.
3. **Notes integration**: pad input respects the existing notes mode — with notes on, tapping a digit toggles that candidate in the selected cell; with notes off, it enters the digit. The erase button clears the cell entry (same semantics as Backspace today).
4. **Keyboard parity**: physical keyboard input keeps working exactly as now — the pad is additive, never a replacement.
5. **Layout**: the pad must not shrink the board below usability on a 360x640 viewport. Portrait-first; landscape must not break.

## Acceptance criteria

- Complete a full game using only touch input (no keyboard) — every interaction reachable.
- Remaining counts correct across entries, erases, mistakes.
- validate.sh extended with mechanical checks for pad presence and wiring.
- No regression in keyboard play (verify.js/mechanical checks updated as needed).

## Explicitly out of scope

- No highlighting aids (separate feature). No undo (separate). No persistence (separate). Do not redesign the visual language — extend the existing minimal style consistently.
