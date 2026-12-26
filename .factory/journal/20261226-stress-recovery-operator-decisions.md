# Stress round recovery — operator decisions (2026-12-26)

## What happened
After the merge-collision storm (PRs #30-35 dead by textual conflict against moving main),
the machinery escalated to the human as designed: 8 intervention requests
("automated actor retries exhausted"). All were resolved with the same decision:
chain abandoned, feature re-enters as fresh submission on stable main.

## Operator decisions
1. No manual rebasing by the operator. Rebuild is machine work on stable main;
   manual conflict resolution would be human doing the machine's job AND risks
   semantic breakage the textual merge cannot see.
2. PRs #30-35 closed as superseded with explanatory comments — terminal external
   state matching the chain-abandonment resolutions. Also prevents merger
   recheck loops from clogging the serial dispatcher while rebuilds are paced.
3. Re-entry is paced, not batch: an operator pacer script
   (scripts/events/stress_pacer.py) enqueues the next feature only when the
   factory is idle (no actor containers + dispatcher log silent 4 minutes).
   Ordering encodes dependencies: 02 difficulty, 05 highlighting, 06 undo,
   07 auto-notes, 08 hints, 04 persistence, 09 statistics, 10 dark mode.

## Design evidence captured
- The escalation path works end-to-end: exhaustion → structured human request →
  resolution → chain termination. First live exercise of the human-in-loop design.
- Pacing-by-operator is the correct current answer for dependent/colliding work;
  in-flight-work awareness inside the factory is a strong future-MP candidate,
  with the pacer as empirical prototype.
- Known defect exercised again: abandon-resolutions may redispatch anyway
  (pre-existing semantics documented in MP-25 corrections). Bounded noise.
