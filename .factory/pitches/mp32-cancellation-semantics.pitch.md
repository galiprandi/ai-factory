# Pitch: cancellation semantics — truthful withdrawal of in-flight work

## 1. Validated final objective

An operator can withdraw a submitted work item truthfully: once a cancellation fact is published for a submission/chain, the factory does not launch further jobs for it. Jobs already running complete their current job boundary (never killed mid-execution), but the chain does not continue, no further chain jobs launch, and the terminal state is recorded as operator-cancelled. Works for intake submissions before they start, chains mid-flight, and reactor-registered work before release.

## 2. Problem and evidence

Evidence journal `.factory/journal/20261229T111000Z-mp31-activated-chrome-in-production.md`: the v1 chrome abandonment resolution did not cancel anything — the chain processed to completion anyway (PR #46). Double gatekeeper verdicts produced duplicate chains for one submission and the operator had no truthful mechanism to stop the duplicate: the kill-cycle attempt was slow, unreliable, and not a designed interaction. Today the only terminal controls are escalation resolutions, which exist only after failure/escalation — there is no way to stop healthy-but-unwanted work. This is a machinery gap that already cost duplicated compute and operator babysitting, and will recur every time a submission is superseded, mis-shaped, or wrongly registered (cf. the MP-31 wrong-base registration, which required a full wasted build-and-abandon cycle).

## 3. Appetite: scope budget

Small-to-medium machinery addition: one new event contract, boundary checks in the dispatcher chain-progression points, reactor integration, regression coverage.

## 4. High-level conceptual solution

Introduce a contract-valid operator cancellation fact (e.g. `ai_factory.work_cancellation.requested.v1`) keyed by the work identifier (intake submission id, chain correlation id, or reactor registration id). The factory treats it as authoritative truth at defined boundaries only:

- **Before job launch**: a triggering event whose chain is cancelled is not acted on; recorded as cancelled-terminal.
- **Between chain steps**: when a job completes and the next step would be triggered, cancellation is checked first — the chain stops instead.
- **Never mid-job**: running jobs complete naturally; their outputs are recorded but do not propagate the chain.
- **Reactor**: cancelled registered work is never released; cancelled-but-released work follows chain cancellation above.

Cancellation is operator-only (actor discipline), idempotent, and irreversible (re-submission is always possible as new work).

## 5. Included scope

- Event contract + schema + fixtures for the cancellation fact.
- Dispatcher boundary enforcement at chain-progression points with regression tests demonstrating: pre-start cancellation prevents first launch; mid-chain cancellation stops continuation after the running job completes; running jobs are never killed; cancellation is idempotent.
- Reactor integration: cancelled registrations are not released (with test), including dependency-satisfied-but-cancelled work.
- Documentation in README/AGENTS where operator procedures live.
- `validate.sh` green.

## 6. No-gos

- No mid-execution job killing as a cancellation mechanism (the operator already has raw docker access if truly needed; the factory semantics stay boundary-clean).
- No cancellation of other operators' or actors' actions retroactively; no editing or negating already-published facts.
- No changes to retry/escalation machinery semantics — cancellation is orthogonal.
- No UI/dashboard work.

## 7. Critical constraints

- Boundary checks must be deterministic and replay-derived (bus truth), consistent with the dispatcher's existing reconciliation model.
- Cancellation of a chain must not orphan merger state: a delivery already merged stays merged truthfully; cancellation stops propagation, not history.
- The mechanism must not race job launch: boundary check happens atomically within the trigger-evaluation decision point.

## 8. Builder freedoms

- Exact event naming and payload shape within contract conventions.
- Exact boundary insertion points in the dispatcher, provided the semantics above hold.
- How reactor/dispatcher share the cancellation projection (each derives from the bus independently, or shared library — builder's choice).
- Test harness details within existing style.

## 9. Explicit rejection criteria

Reject if: any mid-job kill is introduced as part of cancellation; cancellation can be non-idempotent or reversible; a cancelled chain can still launch further jobs in any regression scenario; reactor-released work ignores cancellation; validate.sh is not green; contracts/fixtures are missing.

## 10. Empirical done criteria

1. Regression test: publish submission + cancellation before processing → zero jobs launch, terminal cancelled state recorded.
2. Regression test: chain mid-flight (job running) + cancellation → running job completes, chain does not continue, no further jobs for that chain launch even after dispatcher restart/reconciliation.
3. Regression test: reactor registration + cancellation before dependencies satisfy → never released.
4. Idempotence test: duplicate cancellation facts are harmless.
5. `validate.sh` green including offline suite.

## 11. Shaper recommendation: BET

Small, high-leverage machinery gap with fresh operational evidence of its cost. Unblocks operator sanity permanently; prerequisite mindset for trusting autonomous queue management at scale.
