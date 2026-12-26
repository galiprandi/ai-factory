# Pitch: MP-29 — merge-conflict correction loop on the same audited branch

## 1. Validated final objective

The factory can remediate post-audit merge conflicts through the bounded correction loop instead of retrying a doomed merge, requiring operator conflict resolution, or abandoning an otherwise valid implementation. The correction continues the same branch and pull request, produces a newly audited commit, and only then becomes mergeable.

This is a factory capability increment. It does not manually resolve any product conflict and does not weaken the existing audit, validation, authorship, secret-scanning, or causal-correlation guarantees.

## 2. Problem and evidence

The Sudoku stress round exposed the missing lifecycle cell:

1. smart highlighting PR #37 passed semantic audit at commit `8a3551c3ca11a59c0de627b5c42c7aa35aef947b`;
2. difficulty selection PR #36 merged first;
3. PR #37 became conflicted against the new main;
4. the merger treated GitHub's HTTP 405 “Pull Request has merge conflicts” as a generic job failure and retried the same unchanged merge;
5. an operator-side correction experiment then exposed a second mechanical defect: correction delivery anchors its diff base before the builder runs, so if the builder integrates current main into the continuation branch, already-upstream commits can enter the stale diff range and violate exact-authorship policy even though they are not new actor work.

A fresh re-entry of smart highlighting later merged as PR #42, but that only solved the product instance. The factory still lacks the general capability. The user-directed default is to improve the correction loop for stale/conflicted branches rather than resolve conflicts manually or rely on fresh re-entry.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Deterministic mergeability gate**: before stochastic merger risk arbitration, the merger reads the open PR's machine mergeability state for the same audited commit. `mergeable=false` is classified as a merge conflict/integration-stale state; `mergeable=null` is bounded re-verification because GitHub may compute it asynchronously; `mergeable=true` proceeds through the existing risk-arbitration path.
2. **Race fallback**: if mergeability was stale or uncertain and the actual merge API call still refuses because of conflicts (for example HTTP 405 with conflict evidence), that outcome is classified as a merge conflict, not as a retryable generic failure.
3. **Conflict correction dispatch**: a classified merge conflict feeds the existing bounded Builder correction loop on the same branch/PR. The correction context includes the original pitch, the audited commit, the branch, the current base branch, and precise conflict evidence. The semantic audit pass alone never authorizes merging the later corrected commit.
4. **Integration-specific builder instructions**: the correction prompt distinguishes merge conflicts from semantic audit rejects and CI failures. It instructs the Builder to integrate the locally available current base branch into the existing delivery branch, resolve conflicts coherently while preserving both the pitch and already-merged baseline behavior, commit corrective work, and never push/fetch/rewrite history.
5. **Correct diff-base semantics**: correction delivery must evaluate the deterministic diff policy against the current merge-base with the target base branch at finalization time, not only against the stale pre-agent base. Commits already present upstream must not be misclassified as actor-authored new work. The actor-introduced diff must still be fully subject to authorship, denylist, empty-diff, and secret-pattern policy. If a merge-base cannot be determined, delivery fails closed.
6. **Mandatory re-audit**: a conflict correction produces a new implementation completion in the existing causal correction chain. The new commit must pass independent audit and repository validation before any merge. The merger's same-commit/same-chain gates remain authoritative.
7. **Boundedness**: conflict corrections share the existing bounded implementation/correction budget unless the current architecture already provides a more precise bounded integration budget. Persistent conflicts, impossible resolutions, or exhausted budgets produce exactly one rich human intervention; there is no unbounded retry loop.
8. **Crash and replay discipline**: correction dispatch, delivery, audit, and merge recovery follow the existing checkpoint-first, idempotent, bus-truth semantics. A dispatcher restart must not duplicate externally visible effects.
9. **Observability**: dispatcher logs and retained receipts distinguish merge-conflict correction from CI correction, semantic audit correction, pending mergeability recomputation, generic merge failure, and terminal escalation.
10. **Regression validation**: offline tests cover at least (a) mergeable=false routing to correction, (b) mergeable=null bounded recheck, (c) conflict-shaped merge refusal routing to correction, (d) correction delivery after integrating a newer upstream base, including exact authorship of actor commits and exclusion of already-upstream commits, and (e) mandatory re-audit/same-commit behavior. `./validate.sh` remains green.

## 4. High-level conceptual solution

Extend the merger's deterministic preconditions with integration-state awareness. A conflict is not a stochastic risk question and not a transient retry: it is mechanical feedback that the delivery branch no longer integrates with the base branch. That feedback enters the same bounded correction choreography already used for semantic audit rejects and CI failures, but with integration-specific feedback and corrected diff-base accounting.

The merger remains the last auditor and never resolves conflicts itself. The Builder performs the integration correction. The Auditor independently re-validates the corrected commit. Only then may the merger re-run its deterministic gates, risk arbitration, and pinned merge.

## 5. Included scope

- Merger mergeability classification and race-fallback conflict classification.
- Integration-specific correction context and Builder prompt.
- Correction delivery diff-base finalization fix and regression tests.
- Dispatcher state/log/receipt updates needed to make the path observable.
- Offline/fake-GitHub tests for the new state-machine cells.
- Documentation updates where operator-facing merger/correction behavior is described.

## 6. No-gos

- No manual/operator conflict resolution as the factory behavior.
- No force-push, rebase requirement, or history rewriting requirement. The default integration mechanism is ordinary corrective commits on the same branch.
- No closing/recreating the PR as the primary remediation.
- No semantic conflict-resolution judgment by the merger arbiter.
- No weakening or bypassing exact authorship, denylist, credential scan, secret-pattern scan, pinned-head merge, same-commit audit correlation, or repository validation.
- No merge of a corrected commit using the prior audit pass for a different commit.
- No unbounded retries for merge conflicts, mergeable=null, or API ambiguity.
- No arbitrary user-selected branch integration; the correction integrates the declared target base branch.
- No coupling to the MP-28 Reactor implementation beyond preserving existing event/correlation contracts.
- No changes to Redpanda/Coolify infrastructure.

## 7. Critical constraints

- The correction chain must remain causally inspectable: original pitch → initial implementation → audit pass → conflict correction → new implementation → new audit → merge.
- Because CloudEvents causation is singular, any join-like evidence needed for observability must be payload data rather than invented multiple causation IDs.
- GitHub mergeability may be eventually consistent; null/unknown states degrade to bounded re-verification, never correction or merge.
- A conflict classification must be evidence-based. Generic network/API failures are not conflicts.
- If the upstream base advances again while correction is in flight, the same rules apply recursively to the newer corrected commit.
- Public repository hygiene and existing validation discipline apply.

## 8. Builder freedoms

- Exact internal names for mergeability states, correction feedback kind, log events, helper functions, and test organization.
- Whether diff-base refresh is implemented as a small adapter helper or inside delivery finalization, provided the externally visible semantics and fail-closed behavior match this pitch.
- Exact correction-prompt wording, provided it preserves the integration-specific binding instructions.
- Test fixture design, provided the required behavior cells are genuinely exercised offline.

## 9. Explicit rejection criteria

Reject if any of these occur:

- a conflicted audited branch is retried unchanged as a generic merge failure;
- a corrected commit is merged without a fresh audit pass and green validation for that same commit;
- upstream commits already present in the base branch are treated as actor-authored new delivery work merely because the branch integrated main;
- exact authorship, denylist, or secret-scanning policy is weakened to make the path pass;
- mergeable=null is treated as either mergeable or conflicted without bounded recomputation;
- the correction loop can retry conflicts forever;
- the implementation depends on manual operator git mutation, force-push, or PR recreation;
- tests only mock the happy path without exercising the upstream-integration diff-base defect;
- `./validate.sh` is not green.

## 10. Empirical done criteria

Done means all of these are observable in the implementation evidence:

1. Offline or fake-GitHub evidence shows a passed-audit branch with `mergeable=false` entering Builder correction on the same branch rather than merger retry.
2. Evidence shows a conflict-shaped merge refusal after a green/arbitrated path taking the same correction path.
3. A local git fixture proves that integrating a newer upstream base into a continuation branch no longer causes upstream commits to violate actor-authorship policy, while actor commits and actor-introduced files remain policy-checked.
4. The corrected branch produces a new implementation completion and independent audit input for the new head commit.
5. Budget exhaustion produces exactly one intervention request and no further automated corrections.
6. `./validate.sh` passes.
