# Pitch: reconciliation truthfulness — restart/replay must never resurrect completed or resolved work

## 1. Validated final objective

Dispatcher restart and reconciliation are fully truthful: no chain step is ever re-executed for work whose consequences are already recorded on the bus — no duplicate gatekeeper verdicts for one submission, no redispatch of chains whose delivery already merged, no re-escalation of interventions already resolved, no reprocessing of triggers whose caused outputs exist. The bus remains the only cross-restart witness; local state stays rebuildable cache.

## 2. Problem and evidence

The dispatcher already maintains a bus-derived causal output index keyed by causation (dispatcher.py, CAUSED_OUTPUT_FACT_TYPES) intended to prevent exactly this. Yet in production the gaps are repeatedly evidenced:

1. **2026-12-29 12:46Z**: the original chrome-simplification chain — delivered as PR #46 and superseded by the merged v2 (68df1aa9 in sudoku main) — was redispatched after restart, re-ran a gatekeeper, and escalated as uncertain (intervention 06fba34c). Pure zombie work: the chain's consequences are complete history.
2. **2026-12-29 night**: double gatekeeper processing of one chrome-v2 intake produced TWO pitch.approved facts, which forked two parallel builder chains for identical work; one merged while the operator manually kill-cycled the other. Duplicated compute and operator babysitting directly caused.
3. **Same period**: identical merger escalations re-published multiple times — intervention request e7e7a78d escalated at least twice (11:44Z and again ~12:31Z), 1b7c4d11 likewise — reconciliation re-escalates already-escalated work instead of folding to the existing intervention.
4. **Earlier sessions** (backlog register): an interrupted job reconciles against an already-resolved historical intervention rather than the active generation, misbinding resolutions to the wrong generation.

Pattern: the caused-output index covers some fact types/paths but reconciliation, redispatch-after-resolution, and escalation folding paths have coverage gaps — causation-keyed indexing misses outputs whose causal chain passes through resolution-triggered redispatches, and escalation dedup is not idempotent across restarts.

## 3. Appetite: scope budget

Medium machinery correctness pass: audit every trigger/retrigger/escalation path for truthful bus-derived idempotence, close the gaps, prove with regression tests simulating restart-replay against recorded bus histories.

## 4. High-level conceptual solution

Systematically enumerate every point where the dispatcher decides "act on this event" — initial trigger, retry scheduling, post-resolution redispatch, interrupted-job reconciliation, escalation folding — and make each one consult bus-derived truth: the complete set of caused outputs, resolutions, and terminal facts reachable in the causal chain of the triggering event (transitively, not only direct causation). A trigger whose chain already contains the consequence the action would produce is folded, never re-executed. Escalation publication is idempotent per unresolved intervention subject across restarts.

## 5. Included scope

- Trace-complete audit of dispatcher trigger/retry/reconcile/escalation paths with the idempotence gap of each documented in the implementation claim.
- Transitive causal-chain consequence lookup (or equivalent truthful mechanism) replacing direct-causation-only checks where the gap exists.
- Idempotent escalation: same unresolved subject never produces duplicate intervention requests across restarts.
- Post-resolution redispatch must verify the original work is still incomplete before re-triggering.
- Regression tests replaying recorded bus histories: (a) merged-delivery chain is never redispatched; (b) one intake never yields two gatekeeper executions across restart; (c) resolved interventions never re-escalate; (d) interrupted-job reconciliation binds to the active generation.
- `validate.sh` green.

## 6. No-gos

- No reliance on local state files as the idempotence witness (bus only).
- No suppression of legitimate retries for genuinely failed, unconsumed work — truthfulness cuts both ways: work that truly has no recorded consequence MUST be re-driven.
- No changes to event contracts already emitted (additive only if needed).
- No dropping or rewriting bus history.

## 7. Critical constraints

- Correctness criterion is replay-derived: killing the dispatcher at any point and restarting must converge to exactly the actions a never-interrupted run would have taken.
- The mechanism must handle resolution-caused redispatches: the causal chain of a redispatch passes through the resolution event, and consequence lookup must traverse it.
- Performance: reconciliation scan cost must stay bounded; indexing projections are rebuildable caches, not new truth.

## 8. Builder freedoms

- Exact transitive-chain traversal mechanism (forward index, reverse index, or subject-keyed projection).
- Test harness construction — simulated restart-replay harness shape is free within existing test style.
- Internal refactoring of dispatcher trigger evaluation, provided observable behavior matches the criteria.

## 9. Explicit rejection criteria

Reject if: any regression scenario (a)-(d) still re-executes; legitimate retry of unconsumed failed work is suppressed (over-correction); local state becomes required for idempotence; validate.sh is not green; the implementation claim lacks the per-path gap audit.

## 10. Empirical done criteria

1. Test: bus history containing a complete merged chain + restart → zero new actions for that chain.
2. Test: bus history with one intake + restart mid-gatekeeper → exactly one verdict total, never two pitch.approved.
3. Test: bus history with resolved intervention + restart → no re-escalation; unresolved intervention + restart → exactly one escalation total.
4. Test: resolution-redispatch of genuinely incomplete work still fires (no over-correction).
5. `validate.sh` green including offline suite.

## 11. Shaper recommendation: BET

This is the correctness foundation everything else stands on: cancellation (MP-32), reactor chaining, and unattended operation all presume that restart is safe. Evidence cost so far: duplicated builds, zombie chains, operator babysitting, and one production merge race. Highest-priority machinery MP after the in-flight batch.
