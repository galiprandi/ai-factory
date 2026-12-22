# Pitch: MP-16/17 — repo-owned validation consumption + Merger (combined)

## 1. Validated final objective

The factory closes the full pull-request lifecycle: the semantic audit runs as today while the target repository validates itself through its own CI; when BOTH signals pass for the same commit, the Merger merges the pull request through the credentialed adapter and emits the merge fact; failing checks feed the same bounded correction loop as audit rejects — proven end to end on the real Sudoku repository with a real automatic merge visible on main.

## 2. Problem and evidence

Validated merge policy (2026-12-17): auto-merge only when ALL validations pass; missing/failed/ambiguous validation is never mergeable. Validation ownership decision (2026-12-22): deterministic validation belongs to the target repository's own machinery — the factory imposes no tooling, consumes check results via API, and its only validation is semantic. Today no merge capability exists and PRs accumulate unmerged.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Merge contract**: `merge.completed` v1 — required repository, summary; optional branch, merge commit, PR reference fields within contract discipline; strict schema, registry, fixtures following the established pattern. The only new event type.
2. **Check consumption**: adapter extension to read commit/PR check states from the GitHub API (check runs / commit statuses). Deterministic, credentialed through the existing boundary, redaction preserved. Interpretation documented: all required checks green = validation pass; any failing = fail; missing or pending = validation missing — never mergeable.
3. **Merger actor**: deterministic, no LLM. Correlates by commit AND causal chain: merges only when it holds `audit.completed` pass for the commit AND green checks for the same commit. No judgment beyond conjunction. Silent non-action when signals are missing/stale/failing — state visible in projection.
4. **Merge execution**: adapter extension `merge_pr` — the single deliberate exception to MP-11's no-merge no-go, scoped exactly, policy-checked (both signals re-verified at merge time, not cached), squash strategy documented, no force operations. Emits `merge.completed` caused by the implementation chain.
5. **Check-fail correction loop**: when checks fail for a delivered commit, the failure output (fetched via API, truncated deterministically) feeds a Builder correction dispatch on the same branch/PR — sharing the SAME bounded correction budget with semantic audit rejects (2 correction cycles total per chain). Each correction produces new delivery which re-triggers audit and CI.
6. **Validation bootstrap for the experiment**: the sudoku repository gains its own validation living IN that repository — `validate.sh` plus a GitHub Actions workflow — introduced through the adapter as disclosed experiment setup, not factory machinery. The factory never executes it.
7. **End-to-end evidence**: a real increment pitch runs the complete lifecycle on galiprandi/sudoku — build → audit pass + CI green → automatic merge — merge commit visible on main, `merge.completed` on the bus causally correct.
8. **Failure-path evidence**: at least one cycle where checks fail and the correction loop consumes the failure — natural or adjudicated-fixture design, honestly evidenced.
9. **Backlog evidence**: accumulated open increment PRs processed through the machinery as far as their state honestly allows — documented outcomes, no forced merges.
10. README documents the check-consumption semantics, merger correlation, correction budget sharing, merge execution, evidence reproduction, and the validation-ownership rule.

## 4. High-level conceptual solution

The factory gains no validation infrastructure at all — it gains ears. The Merger listens to two independent witnesses (its own semantic auditor, the repo's own CI) and acts only when both agree on the same commit. The correction loop generalizes to consume mechanical failure feedback from CI alongside semantic findings.

## 5. Included scope

- merge.completed contract with fixtures and registry.
- Adapter extensions: check-state reading + merge_pr, both policy-checked and redacted.
- Merger actor with commit/chain correlation.
- Correction-loop generalization for CI failure feedback with shared budget.
- Sudoku repo validation bootstrap (validate.sh + workflow, disclosed setup).
- Evidence harnesses; backlog processing; README.

## 6. No-gos

- No factory-executed validation infrastructure — no validation runner, no validation containers, no validate.sh execution anywhere in the factory.
- No validation.completed event — the factory emits nothing it did not produce.
- No LLM in merger paths.
- No merge when validation is missing/pending/failed/stale — the validated invariant.
- No human merge gate reintroduction.
- No contract mutations beyond the one addition; no force-push, no branch deletion, no direct-to-main pushes.
- No semantic judgment in merger correlation.
- No parallel job execution; no mutation of MP-01–15 audited behavior beyond integration needs.
- No credentials in containers/logs/evidence — unchanged invariant.

## 7. Critical constraints

- Pass correlation must bind same commit AND same causal chain — cross-chain or stale-commit correlation is a defect.
- Merge-time re-verification: both signals re-checked at execution moment, never cached.
- The correction budget accounting must survive interleavings of semantic and mechanical rejects at the same total bound.
- Check interpretation must be conservative: unknown check systems, partial results, or API ambiguity all degrade to not-mergeable.

## 8. Builder freedoms

- Adapter extension mechanics within policy constraints.
- Merger correlation state representation.
- How CI failure output composes into correction prompts.
- validate.sh/workflow exact contents for the sudoku bootstrap.
- Evidence organization; which increment drives end-to-end evidence.

## 9. Rabbit holes and unknowns

- GitHub check-run semantics (check suites, required vs informational, pending states) have real edge cases — conservative degradation documented beats clever interpretation.
- The accumulated PRs are interdependent increments over unmerged main — merging order and conflicts may block honest backlog processing; documented outcomes beat forced evidence.
- CI minutes and workflow reliability on GitHub's hosted runners are external dependencies — evidence tolerates infrastructure noise but must distinguish it from machinery defects.

## 10. Rejection criteria

Audit rejects if: any merge happens without both same-commit same-chain verified signals; merge-time re-verification is absent; validation execution infrastructure appears in the factory; a validation.completed event exists; the correction budget is unshared or unbounded; credentials appear anywhere; merge evidence is simulated; unknown/pending checks are treated as pass.
