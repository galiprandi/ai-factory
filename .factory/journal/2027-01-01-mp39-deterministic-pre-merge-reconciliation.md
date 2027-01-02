---
type: evidence
created_at: 2027-01-01T23:55:00Z
author: builder
tags: [mp39, merger, mechanical-reconciliation, correction-budget]
related: [2027-01-01-continuous-operation.md]
supersedes: null
---

# MP-39 deterministic pre-merge mechanical reconciliation — implementation evidence

## Context

The sudoku parallel-chain incident class (chain `e3942659`, PR #56): seven parallel chains
aged their delivery branches while sibling chains merged; correction budgets were burned on
mechanically resolvable conflicts and one chain exhausted its entire merge-conflict budget on
pure branch aging, escalating to a human for a mechanically recoverable decision. The approved
pitch required a deterministic reconciliation step in the merge path before any agent-driven
correction: mechanical classification, verification of the reconciled tree against the target
repository's own validation gate before any push, integration with the merge path, truthful
causal bus facts, and a hard bound of at most one reconciliation per arbitration cycle.

## Implementation (this branch)

- `ai_factory_github.adapter`: new mechanical primitives — `apply_merge_tree` (no-commit diff3
  merge with byte-exact hunk resolution application; any leftover marker, uncovered hunk, or
  drifted content aborts fail-closed), `capture_conflict_evidence` (exact per-hunk ours/base/
  theirs line capture), `commit_merge_tree`, `abort_in_progress_merge`.
- `ai_factory_runtime.delivery`: the conservative explicit mechanical definition — a conflict
  hunk is mechanically resolvable ONLY when the diff3 base region is empty AND both sides added
  disjoint non-empty blocks; identical or intersecting additions, empty sides, non-empty base
  regions, non-textual conflicts, and unparsable markers are all semantic by construction. The
  deterministic resolution preserves both sides verbatim in stable order (delivery-side lines
  first, then base-branch lines). `validate_reconciled_tree` runs the target repository's own
  gate (`validate.sh` at the root; absence of a discoverable gate is unverifiable-by-construction
  failure). `attempt_mechanical_reconciliation` was rewritten end-to-end:
  probe → classify → apply resolutions → verify → only then commit+push. Outcomes:
  `reconciled`, `already-current`, `semantic-conflict`, `verification-failed`, `unresolvable`.
  Verification failure means the reconciliation did not happen — nothing is ever pushed.
- Contract evolution: new operational event type `ai_factory.merge.reconciliation_recorded.v1`
  with strict payload schema, registry entry, 1 valid + 8 invalid fixtures.
- `lifecycle_merger`: every reconciliation attempt publishes the contract-validated fact
  causally rooted in the triggering audit pass — including semantic classifications,
  verification failures, and machinery failures. Semantic conflicts enter the correction loop
  with the exact semantic-hunk evidence attached in both the structured conflict evidence and
  the rendered findings text (`render_reconciliation_evidence_section`). At-most-one-per-cycle
  is enforced by a closure guard independent of the control-flow argument.

## Acceptance-criteria evidence (offline, `tests/test_mp39_mechanical_reconciliation.py`, 20 tests)

- Adjacent-line fixture (`registry.txt`, both sides append distinct blocks at the same EOF
  position): reconciled, VERIFIED before push (verification receipt captured), pushed
  non-forced as one ordinary merge commit, both entries present in stable order in the merged
  tree, zero correction budget consumed end-to-end at dispatcher level — no correction context,
  no implementation completion beyond the delivery, no escalation. The reconciliation fact on
  the bus is contract-valid and causally rooted in the audit pass.
- Semantic fixture (`config.txt`, both sides rewrite `setting=original` to opposing values):
  classified semantic, never force-resolved, remote branch byte-identical to before, correction
  dispatched carrying the exact hunk evidence (`setting=delivery` vs `setting=baseline` over
  base `setting=original`) in structured form and in the findings text.
- Verification failure (poisoned `validate.sh` on main): outcome `verification-failed`, the
  failure output is in the receipt, the delivery branch is untouched, no push key exists.
- e3942659-class accounting regression: the mechanical path demonstrably never creates a
  correction context — impossible-by-construction evidence, since correction budget counters
  only advance inside correction dispatches.
- Boundedness: exactly one reconciliation invocation per arbitration cycle even with the full
  merge-path re-verification running.

`./validate.sh`: 890+ tests green (offline, network hard-disabled), including all pre-existing
suites.

## Ambiguity resolutions (surfaced per builder instructions)

1. "Verification gate" defined as `validate.sh` at the target repository root (executable-bit
   agnostic, run through bash); a repository without a discoverable gate is unverifiable by
   construction — the reconciler never guesses at validation and never pushes unverified trees.
   In production the sudoku-class repositories carry `validate.sh`; CI remains the merge-time
   re-verification witness as before.
2. Resolution ordering for mechanical both-sides-additions: delivery-side lines first, then
   base-branch lines — deterministic, stable, both sides verbatim.
3. The pre-existing outcome vocabulary `conflict` was renamed to `semantic-conflict` because
   the pitch requires the classifier to distinguish mechanical from semantic explicitly;
   pre-existing tests were updated accordingly.
4. Reconciliation facts failing to publish (bus failure) are logged loudly but do not block the
   merge path: the facts are observability/truth, while the merge machinery's determinism does
   not depend on them.

## Implications

- Mechanical conflicts never enter the agent correction budget by construction; the budget is
  now spent only on genuinely semantic work.
- Correction prompts for merge conflicts now carry exact machine evidence of which hunks are
  semantic, ending blind re-derivation.
- The reconciliation is deliberately conservative: any doubt is semantic. False negatives cost
  one correction cycle; false positives are impossible by construction.
