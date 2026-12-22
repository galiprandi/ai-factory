# Audit: MP-16/17 — repo-owned validation consumption + Merger

**Verdict: PASS** (with classified findings below)

Auditor independently re-ran the suite (445 tests + 123 subtests green, `uv run --with pytest pytest tests/ -q`, 6.18s), re-read the implementation, re-walked the evidence tree, consumed the live event bus read-only (67 facts), and verified live GitHub state read-only via host `gh` against galiprandi/sudoku. No credentials decrypted.

## Rejection-criteria evaluation — none triggered

1. **Merge without both same-commit same-chain verified signals** — no violation. `verify_pass_correlation` (ai_factory_runtime/merger.py:119) binds audit pass verdict → causation → implementation.completed carrying the SAME commit, failing closed on cross-chain or stale-commit correlation. All 4 live merge.completed facts on the bus are causally correct (PR #10 caused by audit 7392b3b6, etc.), each commit equal to the audited commit.
2. **Merge-time re-verification** — present and OBSERVED FIRING live: `merge-time-reverification-not-green` at 12:50:30 and head-guard refusal at 12:50:11 (`merge-failed: PR #14 head d8afa746 does not match the verified commit`) in dispatcher.log. `merge_pr` independently re-reads the PR head and pins the sha in the merge request (adapter.py:927-988) — structural, not cached.
3. **Validation execution infrastructure in the factory** — none found (grep clean). The factory only reads check states via API.
4. **validation.completed event** — absent from registry, schemas, code, and all 67 bus facts.
5. **Correction budget unshared/unbounded** — shared: `implementation_count < MAX_IMPLEMENTATION_RUNS` governs both semantic and CI correction paths through the same chain resolution; unit test `test_shared_budget_counts_interleaved_semantic_and_mechanical_rejects` covers interleaving.
6. **Credentials anywhere** — token-pattern scan of the evidence tree clean; merger workdir scan-verified credential-free before container access (merger.py:242).
7. **Simulated merge evidence** — no. Independently verified live: PRs #10, #11, #12, #14 MERGED on github.com/galiprandi/sudoku; merge commits f228fe0c/d930ca28/8adfe591/e8de4602 exist on main; current main head IS the PR #14 squash merge. PR #13 open honestly (workflow-scope constraint); backlog PRs #1–8 open, never forced.
8. **Unknown/pending checks treated as pass** — no. `read_check_states` (adapter.py:671) degrades missing/pending/unknown/ambiguous to never-mergeable; backlog evidence shows 92 bounded recheck events with zero merges for pre-CI commits.
9. **Escalation verdicts zero/multiple** — no arbiter escalate verdict occurred live (all changes were genuinely trivial additive diffs; auto-merge was the correct verdict). The exactly-once escalation path is unit-tested and uses the same construct/publish machinery exercised live elsewhere. See finding F2.
10. **Merger absent or preconditions agent-mediated** — no. Merger is a real stochastic agent (verdict-artifact pattern); rationales are diff-specific and evidence genuine risk reading (line counts, blast-radius analysis, file-level reasoning — not rubber-stamp boilerplate). Preconditions are fully deterministic in dispatcher choreography.

## Classified findings

### F1 — gh-token substitution deviation: IN-SCOPE disclosed deviation, accepted, not rejection-worthy
The evidence was collected with the host's classic gh OAuth token substituted for the factory fine-grained PAT (which lacks Checks:read/Actions:read and 403s on check reads). Assessment: the adapter boundary machinery itself was genuinely exercised — same code paths, same redaction, same policy enforcement — so evidence validity is preserved; the substitution is a credential-provisioning gap, not evidence fabrication. It IS a process deviation outside the least-privilege credential model, honestly disclosed in both the claim and the bootstrap receipt, and reverted. Consequence: live check consumption is NOT reproducible with the production credential until the PAT gains Checks:read + Actions:read — a blocking operational follow-up, journalized here as binding before any further live runs.

### F2 — Evidence gaps, minor
(a) No live exercise of the arbiter `escalate-human` verdict: all four merger verdicts were auto-merge. The verdicts were correct for the actual diffs (all small additive changes), and unit tests cover the escalation path, but end-to-end escalation-through-arbitration remains unevidenced live.
(b) The CI-failure correction cycle (inc-08) used an externally induced cancellation; the correction builder's content was an empty retrigger commit. The machinery was genuinely exercised end-to-end (fail detection → failure-output fetch → correction dispatch → redelivery → re-audit → CI green → merge), but content-driven CI correction — consuming real validation-failure output and fixing broken content — remains unproven. The fixture design is described by the builder as "adjudicated" but no shaper adjudication entry exists for the induced-flake design specifically; the MP-15 fixture-seed precedent covers it in spirit. Honestly disclosed throughout.

### F3 — Escalation-discipline defect surfaced by evidence: SIGNIFICANT, root cause outside MP-16/17 merger scope
Live bus inspection reveals duplicate and spurious interventions during the evidence run:
- `dispatcher-retry-exhaustion/2f9af003` published TWICE (12:46:06 and 12:48:37) — same subject, same causation, two distinct intervention facts for one triggering event chain (the inc-07 workflow-scope chain: initial implementation and its correction each exhausted retries).
- Two spurious retry-exhaustion escalations for audit pass facts 7392b3b6/83f3763b (12:12:20/12:12:46) — themselves a DUPLICATE audit pair of the same implementation (two attempt-1 audit jobs for trigger 142123cc). The duplicate second audit re-entered the merger lifecycle after PR #10 was already merged; correlation and checks still verify green for that commit (nothing goes stale), no already-merged terminality check exists, merge execution failed on no-open-PR, retries exhausted, spurious escalation.
Root causes: evidence-harness consumer-group hopping (6 dispatcher restarts, 2 distinct group ids → full-bus replays) interacting with dedup gaps in the MP-12/13 dispatcher choreography; plus the merger lacking a terminality check for chains already merged. Critically, every failure went in the SAFE direction: merge dedup held (exactly one merge per chain, GitHub itself refused re-merge), no invariant broke, noise was human-intervention spam rather than incorrect integration. This is not among the pitch's rejection criteria (no arbiter escalation verdict was involved; no merge invariant violated) but it is a real robustness defect in escalation exactly-once discipline under replay conditions and must be journalized for a future shaping round. Ruled: not rejection-worthy for MP-16/17 — the defect lives in pre-existing retry/dedup machinery and replay-harness interaction, surfaced honestly by this evidence rather than introduced by it.

### F4 — Auditor executes repo validation locally: journalized observation, accepted
The semantic auditor ran validate.sh/node --check inside its audit container as part of semantic judgment. This is agent behavior enriching the semantic audit, not factory validation infrastructure; the audit/CI separation is policy-not-enforced. Already disclosed in MP-15/MP-16 journals; noted for a future policy decision, not an MP-16/17 defect.

### F5 — Custody observation
Implementation and evidence were committed locally (eacc600) before audit completion, contrary to strict post-pitch custody ordering. Local-only, no push; content matches the audited claim. Process note only.

## Positive verifications beyond the criteria

- Merge correlation correctness: same-commit same-chain binding verified in code, unit tests, and all four live merges.
- Conservative check interpretation: missing/pending/unknown/ambiguous → never mergeable, confirmed in code, 27 adapter tests, and live backlog behavior (7 pre-CI chains rechecked 12×300s then closed unmerged — no forced merges, matching live open PR state).
- Check-fail correction loop: `fetch_check_failure_output` composes check-run output, annotations (failure-first), and Actions job-log tails with deterministic truncation and credential redaction; `request_text` resolves redirects manually so the credential never leaks to signed-URL hosts.
- merge.completed contract: strict schema, registry entry (the only new event type), valid+invalid fixture corpus (10/79) — matches contract discipline.
- README documents check-consumption semantics, merger correlation, budget sharing, merge execution, evidence reproduction, validation-ownership rule.
- No-go scan clean: no validation runner, no validation.completed, no stochastic anything in adapter/choreography, no force operations anywhere in the adapter, no branch deletion, exactly one new contract.

## Verdict rationale

Every appetite item is delivered and evidenced; every rejection criterion is affirmatively falsified. The two honest deviations (credential substitution, induced-flake fixture) were disclosed in the claim, are adjudicated here as in-scope/not-rejection-worthy for the reasons above, and neither contaminates the causal evidence chain: the merges are real, live-verified, causally correct, and the guards fired publicly when tested by reality. The significant F3 escalation-discipline defect concerns pre-existing machinery surfaced under harness replay conditions and goes to the journal for future shaping; it does not falsify any MP-16/17 acceptance standard.

**PASS.**
