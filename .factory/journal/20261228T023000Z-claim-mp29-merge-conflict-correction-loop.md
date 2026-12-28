---
type: claim
created_at: 2026-12-28T02:30:00Z
author: builder
tags: [mp29, merger, merge-conflict, correction-loop, delivery]
related: [20261226T094500Z-claim-mp28-event-driven-reactor]
supersedes: null
---

# MP-29 implementation claim — merge-conflict correction loop on the same audited branch (implementation claim, not acceptance evidence)

## Context

MP-29 pitch approved by the user: remediate post-audit merge conflicts through
the bounded correction loop on the same branch and pull request, instead of
retrying a doomed merge, requiring operator conflict resolution, or abandoning
an otherwise valid implementation. The motivating incident was sudoku smart
highlighting PR #37: semantic audit passed at commit `8a3551c`, difficulty
selection PR #36 merged first, PR #37 became conflicted, and the merger treated
GitHub's HTTP 405 "Pull Request has merge conflicts" as a generic retryable
job failure. The operator-side correction experiment then exposed the second
mechanical defect: correction delivery anchors its diff base before the agent
runs, so integrating current main pulls already-upstream commits into the
stale diff range and violates exact authorship policy.

## Entry (builder implementation claim)

Implemented exactly the approved scope, nothing more:

- **Merger mergeability gate (deterministic, before stochastic risk
  arbitration).** After audit-pass correlation, already-merged terminality,
  and green repository checks, the merger reads the open pull request's
  machine `mergeable` field for the exact audited commit
  (`read_open_pr_state`, `classify_open_pr_mergeability`).
  `mergeable=false` is a merge conflict and dispatches the bounded Builder
  correction loop before arbitration ever runs; `mergeable=null` (GitHub
  computes asynchronously) degrades to the existing bounded re-verification
  (12 rechecks, 5 minutes apart); only `mergeable=true` proceeds to the
  unchanged risk-arbitration path.
- **Race fallback.** At merge time, after a clean gate and an `auto-merge`
  verdict, a refusal carrying conflict evidence raises
  `MergeConflictError` (`ai_factory_github`) and takes the same correction
  path instead of a generic retryable failure. Evidence-based only: HTTP
  405/409/422 **and** body text naming the conflict (for example "Pull Request
  has merge conflicts"), or a live `mergeable=false` read for the pinned head.
  Generic network/API failures (including 405 without conflict text and any
  500) remain generic merge failures; an unreadable PR state degrades to
  bounded re-verification. The merge request stays pinned to the verified sha.
- **Integration-specific correction context and Builder prompt.**
  `feedback_kind=merge-conflict` correction carries the original pitch (via
  the dispatch's pitch-rooted triggering event), the audited commit, the
  branch, the current base branch, and structured `conflict_evidence`. The
  prompt is distinct from the semantic and CI prompts: the work was accepted,
  only the branch is stale — integrate the locally available current base
  branch, resolve coherently preserving both the pitch and the already-merged
  baseline behavior, commit corrective work on the same branch, never
  push/fetch/rebase/force.
- **Diff-base finalization fix.** Correction delivery re-derives the diff
  policy base from the CURRENT merge-base with the target base branch at
  finalization time (`current_merge_base`, `diff_base_ref`), so commits
  already upstream leave the actor diff range. The actor-introduced diff stays
  fully subject to authorship, denylist, empty-diff, and secret-pattern
  policy. An undeterminable merge-base fails closed. The refreshed base is
  recorded in the delivery receipt (`diff_base_refresh`) and the context
  checkpoint round-trips it so crash recovery resumes the same semantics.
- **Mandatory re-audit.** The correction produces a new
  `implementation.completed` caused by the audit pass fact in the same causal
  chain, so the new head commit must pass its own independent audit and
  repository validation; the merger's same-commit/same-chain gates and the
  pinned merge stay authoritative. A prior audit pass never merges a corrected
  head.
- **Boundedness and idempotence.** Conflict corrections share the existing
  budget (at most 3 builder runs per implementation chain, counted by the
  same causation walk, interleaved with semantic and CI corrections). A second
  conflict after a correction re-enters the same rules at the next cycle.
  Exhaustion publishes exactly one `merge-conflict-budget-exhausted`
  intervention and terminates. The dispatch reuses the same record-key
  transform and `publish_intervention_event_once` dedup, so replay/restart
  cannot duplicate externally visible effects.
- **Observability.** Logs and retained state distinguish:
  `merger-mergeability-classified` (machine state),
  `merger-merge-conflict-classified` (gate vs merge-time refusal source),
  `merger-conflict-correction-dispatch` / `correction-dispatch-created` with
  `feedback_kind=merge-conflict` (versus `ci-failure` and `audit-reject`),
  `merger-recheck-scheduled` with reason `mergeability-pending-recomputation`,
  `merger-pr-state-read-transient-failure`,
  `merger-conflict-budget-exhausted`, and the unchanged `merge-failed` outcome
  for generic merge failures. The merge-window receipt records a
  `merge-conflict-classified` stage; the store record carries the structured
  evidence; the delivery receipt records the diff-base refresh.
- **Regression tests.** `tests/test_mp29_merge_conflict_correction.py`
  (31 offline tests) covering: mergeable=false routing to correction before
  arbitration; mergeable=null bounded recheck and its bound; conflict-shaped
  merge refusal after a green arbitrated path; generic refusals staying
  generic; evidence-only classification; budget exhaustion with exactly one
  intervention and replay dedup; recursion into the next correction cycle;
  the integration prompt's distinctness; the diff-base defect against a real
  local git fixture (stale base pinned as still-violating, upstream commits
  excluded after integration, actor commits and actor-introduced denylisted
  files still policy-checked, undeterminable base fails closed, checkpoint
  roundtrip); the corrected chain's new completion causality; and the
  prior-audit-pass-never-merges-the-corrected-head guarantee.
- **Documentation.** README: merger precondition list gains the
  integration-state gate; new MP-29 section describing classification, the
  correction/re-audit/budget semantics, diff-base finalization, and
  observability.

Files: `ai_factory_github/adapter.py`, `ai_factory_github/__init__.py`,
`ai_factory_runtime/merger.py`, `ai_factory_runtime/delivery.py`,
`ai_factory_runtime/dispatcher.py`, `tests/test_mp29_merge_conflict_correction.py`
(new), `tests/test_merger.py`, `tests/test_post_capture_recovery.py`,
`tests/test_dispatcher_audit.py`, `README.md`, this journal entry.

## Underspecification resolutions (surfaced, never silent)

1. **No open PR / PR head not the audited commit.** The pitch classifies the
   machine mergeability state "for the same audited commit" but does not say
   what to do when the open PR's head is not the audited commit or no open PR
   exists. There is no machine state that can speak for the audited commit in
   those cases. Resolution: keep the pre-existing loud behavior (the pinned
   merge refuses and the existing failure machinery owns it) rather than
   inventing a state, changing terminality, or silently dropping the human
   escalation those paths already produce; the classification is logged
   (`merger-open-pr-absent` / `merger-open-pr-head-mismatch`) so the drift is
   observable before arbitration runs. Any future/unknown classification value
   also falls here (never a merge).
2. **"Current base branch" in the correction context.** Resolved as: the pull
   request's own `base_ref` when present, else the pitch routing block's
   declared base branch. The declared routing base branch remains the
   authoritative integration target — it is what the correction prompt
   instructs and what delivery validates (fail-closed on a malformed block),
   and a malformed block still surfaces loudly in the existing paths instead
   of being duplicated at the gate.
3. **Conflict-evidence text coupling.** The merge refusal is classified from
   the API seam's pre-redacted refusal message (status + body text), because
   that is where the HTTP status and body survive. The message shape is
   produced by this repository's own adapter and pinned by tests.
4. **Diff-base refresh scope.** Applied to correction deliveries only
   (initial-delivery semantics unchanged), matching the pitch's wording and
   keeping the change minimal.
5. **Semantic correction feedback label.** To make all three correction kinds
   uniformly distinguishable in retained state, semantic audit rejects now
   also carry an explicit `feedback_kind=audit-reject` (prompt selection
   unchanged).

## Environment limitation (disclosed, not silently papered over)

`./validate.sh` could not be executed in this build sandbox: the pinned
third-party dependencies (`confluent-kafka`, `jsonschema`,
`agent-client-protocol` + `pydantic`) are not installed here, there is no
`pip`, and there is no network access to install them. To obtain real test
signal without touching the repository, the full offline suite was executed
against out-of-tree import stubs placed on `PYTHONPATH` **outside** the
repository (a minimal Draft 2020-12 validator subset covering exactly the
keywords used by `contracts/events/schemas/**`, plus import-only stubs for
`confluent_kafka` and `acp`). Under that harness the entire offline suite
passes: 591 tests, 11 skipped, `NO-NETWORK OFFLINE EVIDENCE: PASS`, both
before the change (560 tests) and after. The stubs are not committed and must
not be treated as `./validate.sh` evidence; the repository's own validation
must be re-run in the factory's dependency-complete environment.
