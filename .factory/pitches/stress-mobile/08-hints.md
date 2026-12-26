# Feature: hint system with technique explanations

## Context

Medium players stuck mid-puzzle want help that teaches rather than solves. Brainium's acclaimed hint system explains WHY. Expert players scorn answer-only hints but appreciate logical justification. The game has difficulty levels and a generator producing puzzle+solution pairs.

## What to build

1. **Hint button**: touch-friendly, always available during play, unlimited use (this is a single-player puzzle game — hint abuse is self-punishing).
2. **Hint behavior**: on tap, the system selects one solvable empty cell and fills in the correct digit as a permanent correct entry (counts as player progress, triggers the same cascading effects as a manual correct entry — except it does not count as a mistake risk obviously).
3. **Explanation**: with the hint, a brief message names the simplest logical technique that justifies the placement. Technique detection scope is CAPPED for buildability:
   - Naked single (only one candidate possible in the cell)
   - Hidden single (only one place in a row/column/box for that digit)
   - Fallback when neither applies: the hint still fills the cell but the message honestly says the position requires more advanced techniques — never fabricate an explanation.
4. **Selection logic**: prefer cells explainable by the simplest techniques. If multiple candidates, pick any simple one — no need for optimal pedagogy.
5. **Endgame safety**: hint on a nearly-complete board, or after game over, must behave sanely (disabled or no-op with message).

## Acceptance criteria

- Hints correct against the puzzle's solution in all cases.
- Explanations accurate — a naked single claim must be verifiably a naked single.
- validate.sh extended with logic tests for both technique detectors.
- No path to hint-fabricated explanations.

## Explicitly out of scope

- No advanced technique detection (no pairs, pointing, X-wings — the honest fallback exists precisely for those). No hint limits or penalties. No visual walkthroughs/animations.
