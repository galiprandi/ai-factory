# Implementation CLAIM — MP-25 corrections round 2: verdict-terminality reconciliation

This is an implementation claim, not acceptance evidence. It corrects exactly the blocking re-audit finding C1 in `.factory/journal/20261224-221430Z-audit-mp25-corrections.md` — human-approved redispatch of an uncertain gatekeeper submission swallowed by unconditional verdict reconciliation — while preserving the round-1 protections that audit verified. Nothing else is in scope. An independent auditor must verify this claim empirically.

## Reconciliation design: verdict terminality

The root cause of C1 was that round-1 reconciliation treated every prior verdict as terminal. Verdict types are not uniform:

- **`buildable`/`not-buildable` verdicts are terminal outcomes of the gatekeeper judgment.** Once one is bus reality, re-execution is never legitimate recovery. They reconcile without re-execution in every circumstance, exactly as round 1 established.
- **`uncertain` verdicts are terminal only while the uncertainty intervention is unresolved.** The intervention's first documented option is "provide guidance and approve re-dispatch of the original submission", and the pre-existing resolution machinery implements any applied resolution as redispatch of the original trigger. A `human_intervention.resolved` fact caused by the submission's uncertainty intervention therefore means a human explicitly ordered a fresh judgment: the prior uncertain verdict is **superseded** and must not short-circuit re-execution.

The implementation is one pure selection function, `select_effective_gatekeeper_verdict` (`ai_factory_runtime/dispatcher.py:156-240`), used at every gatekeeper verdict-reconciliation site:

1. retry/entry reconciliation in `_run_gatekeeper_lifecycle` (`dispatcher.py:2180`) — the site of the C1 regression;
2. post-execution completion verification in `execute_record` (`dispatcher.py:3019-3022`) — required because a superseded uncertain verdict sits earlier in bus order than the fresh verdict the re-execution just published, so plain first-match scanning would have re-applied the old escalation even after a correct re-run;
3. startup interruption reconciliation in `reconcile_interrupted_records` (`dispatcher.py:536-550`) — the same terminality defect class in the sibling path: a crash during a redispatched run must resume the incomplete work, not re-escalate into the already-resolved intervention.

Selection semantics: among verdict facts caused by the submission, in bus order, the first verdict that is not superseded wins. An uncertain verdict is superseded iff a resolution fact caused by the submission's `gatekeeper-uncertainty/<submission-id>` intervention appears **after it in bus order**. Ordering is the necessary witness because the intervention fact is subject-idempotent: repeat uncertainty generations reuse the same intervention fact, so causation alone cannot distinguish which resolution supersedes which verdict generation (empirically exercised by the repeated-generations test). When no supersession exists the selection is exactly the first match in bus order — identical to round-1 behavior, which is why the round-1 protections are preserved unchanged.

Non-gatekeeper actors are untouched: their completion verification still uses plain `scan_completion`.

## Verdict-type matrix (walked honestly)

Rows: verdict type of the prior landed fact. Columns: publication outcome × human involvement.

| prior verdict | publication outcome | human involvement | correct behavior | evidence |
|---|---|---|---|---|
| buildable | ambiguous (write landed, ack lost), plain retry | none | reconcile, **no rerun**, exactly one verdict, exactly one submission-scoped pitch | round-1 test 1, re-verified green |
| buildable | truly failed (no write) | none | retry re-executes once; exactly one verdict/pitch at end | round-1 test 2, re-verified green |
| buildable ×2 distinct ids | both landed | none | one submission-scoped pitch total | round-1 test 3, re-verified green |
| buildable pitch write | ambiguous pitch write | none | outcome re-application reuses landed pitch, zero new pitches | round-1 test 4, re-verified green |
| any | bus unreadable | n/a | fail closed `completion-reconciliation-failed`, no preparation/agent | round-1 test 5, re-verified green |
| not-buildable | ambiguous, plain retry | none | terminal: reconcile, **no rerun**, zero pitches/interventions | **new** `test_ambiguous_negative_publication_reconciles_without_rerun` |
| uncertain | ambiguous, plain retry | none | verdict did land: reconcile, **no rerun**, exactly one verdict, exactly one intervention, terminal escalation | **new** `test_ambiguous_uncertain_publication_without_human_reconciles_without_rerun` |
| uncertain | landed cleanly | resolution approves redispatch | **MUST re-execute** (runtime called), exactly one new verdict, no new/reused intervention loop, fresh outcome applied | **new** `test_human_redispatch_after_uncertain_resolution_reexecutes_gatekeeper` |
| uncertain → buildable | second verdict write ambiguous | after redispatch | redispatch executes (run 2); its own ambiguous write still reconciles — **no third run** | **new** `test_ambiguous_verdict_after_redispatch_still_reconciles_without_third_run` |
| uncertain → uncertain → buildable | clean writes, two resolutions of the same subject-shared intervention | two redispatch approvals | each redispatch re-executes (3 runtime calls total); loop terminates on the fresh buildable judgment | **new** `test_repeated_uncertain_generations_each_redispatch_reexecutes` |

The meta-lesson of round 1 is answered directly: the absence of a test for the resolution/redispatch cell is why the regression escaped. That cell now has fault-injection coverage that provably would have caught it.

## Evidence

1. **Regression-reproduction fault injection** — `tests/test_mp25_redispatch_reconciliation.py`, 5 tests, all green. Combined output with the 5 round-1 tests (10/10 OK): `.factory/evidence/mp25-corrections-r2/correction-tests-output.txt`.
2. **Mutation check** — the new test file was run against the *unfixed* round-1 dispatcher (committed state `b81abaa`): 3 of 5 tests FAIL (`test_human_redispatch_after_uncertain_resolution_reexecutes_gatekeeper`, `test_ambiguous_verdict_after_redispatch_still_reconciles_without_third_run`, `test_repeated_uncertain_generations_each_redispatch_reexecutes`); against the fixed dispatcher all pass. Output: `.factory/evidence/mp25-corrections-r2/mutation-check-unfixed-dispatcher.txt`, procedure note `.factory/evidence/mp25-corrections-r2/mutation-check-note.json`. The two pure-retry reconciliation tests pass in both versions, as they should: that original protection was never defective.
3. **Regression evidence for round-1 protections** — all 5 original ambiguous-publication tests re-run green inside the same suites and inside full validation.
4. **Full offline validation** — `./validate.sh`: **527 tests passed** (522 prior + 5 new), `NO-NETWORK OFFLINE EVIDENCE: PASS`. Output: `.factory/evidence/mp25-corrections-r2/validate-output.txt`.
5. Operator documentation updated to state the terminality rule plainly (`README.md:79`).

## Scope accounting and deviations

Changed implementation surface:

- `ai_factory_runtime/dispatcher.py` — the verdict-terminal selection function and its use at the three gatekeeper reconciliation sites, plus directly related comments/docstrings. No other actor path altered.
- `tests/test_mp25_redispatch_reconciliation.py` — new offline fault-injection coverage.
- `README.md` — one paragraph extended with the terminality rule.
- `.factory/evidence/mp25-corrections-r2/` — correction evidence only.

No builder, auditor, merger, contract, catalog, prompt, broker, or ingestion behavior was changed. No live harness rerun, no broker mutation. No reshape claimed.

Deviations from the correction direction, stated honestly:

1. The direction suggested "a distinct execution/causation boundary or an explicit bypass/rekeying" as an example. I implemented neither a bypass flag nor rekeying; instead the reconciliation itself gained terminality semantics, because the bus already contains the causal witness needed (the resolution fact). This is strictly stronger than a record-state bypass: it survives process restart and store loss, and it keeps the retry protection intact for post-redispatch ambiguous publication — a cell a blanket bypass would have broken.
2. Startup interruption reconciliation (`reconcile_interrupted_records`) was included although the re-audit reproduction did not exercise it: it is the same verdict-reconciliation defect class (a superseded uncertain verdict would be folded back into escalation there too). Behavior changes only for superseded verdicts; all pre-existing interruption tests pass unchanged.
3. The resolution machinery treats any applied resolution as redispatch regardless of which documented option the human intended (pre-existing semantics, unchanged here). The supersession rule mirrors exactly that machinery: any resolution fact after the verdict supersedes it. Distinguishing "abandon" from "redispatch" resolutions would be a reshape, not a correction.

Honest limitations carried forward unchanged: singleton-dispatcher invariant remains operational documentation; a late-landing ambiguous write can still produce a duplicate semantic judgment in the scan-before-visibility window, with the submission-scoped pitch subject as the second line of defense; no live uncertain exemplar exists (unchanged evidence gap unrelated to C1).
