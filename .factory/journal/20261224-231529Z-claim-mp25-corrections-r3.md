# Implementation CLAIM — MP-25 corrections round 3: generation-bound checkpoint recovery

This is an implementation claim, not acceptance evidence. It corrects the round-3 rejection in `.factory/journal/20261224-225626Z-audit-mp25-r2.md`: a crash-retained MP-21 checkpoint/artifact from a superseded uncertain generation could be resurrected as the human-approved redispatch. It also closes the documented single-partition and store-loss documentation residuals. An independent auditor must verify this claim empirically.

## Root cause and correction design

Round 2 made terminality correct for bus scans but left MP-21 post-session checkpoint recovery generation-blind. Durable evidence proved only that *some* gatekeeper session completed; it did not prove that the session belonged to the verdict generation still effective after human resolution.

The correction is causal generation rekeying:

1. `select_gatekeeper_redispatch_boundary` (`ai_factory_runtime/dispatcher.py:187-239`) projects the same ordered bus history used by terminality selection into a generation key:
   - generation zero has boundary `None`;
   - the first resolution ordered after an active unresolved uncertain verdict supersedes that generation and its event id opens the next generation;
   - duplicate/premature resolution noise while no next uncertain verdict exists does not rekey the generation, because it cannot supersede a verdict that does not exist yet;
   - when the next uncertain verdict exists, a later resolution opens the following generation.
2. `scan_gatekeeper_terminality` (`dispatcher.py:878-895`) reads effective verdict and generation boundary from one ordered bus snapshot, avoiding mixed-generation independent scans.
3. New gatekeeper lifecycle checkpoints persist `generation_boundary_event_id` before container execution (`dispatcher.py:2418-2434` in the lifecycle checkpoint construction path).
4. `_find_recoverable_session_execution` now accepts an optional required generation boundary and rejects otherwise durable candidates whose checkpoint boundary differs (`dispatcher.py:1054-1131`). Audit and merger callers do not pass the parameter and retain unchanged MP-21 behavior. The gatekeeper caller passes the bus-derived boundary (`dispatcher.py:2395-2401`).
5. Legacy checkpoints lack the field and therefore count as generation-zero evidence: reusable in the unresolved initial generation, inert after any redispatch resolution. A hypothetical pre-upgrade artifact actually produced after a resolution cannot prove that fact and is conservatively not reused; correctness is preserved at the cost of one fresh execution in that upgrade-transition window.

The invariant is therefore closed rather than cell-patched: MP-21 durability evidence can reuse work only when terminality evidence says the work still belongs to the current generation. Durability never overrides supersession.

## Full recovery × terminality matrix

The detailed evidence artifact is `.factory/evidence/mp25-corrections-r3/recovery-terminality-matrix.md`. The matrix is reproduced here for claim completeness.

“Reuse” surfaces are: bus verdict reconciliation, MP-21 checkpoint artifact recovery, and post-execution effective-completion verification. Startup reconciliation never reads workdir artifacts directly. Every non-startup execution enters the same lifecycle order: bus terminality scan → checkpoint recovery → fresh preparation/execution.

| terminality / artifact state | trigger / path | required behavior | evidence |
|---|---|---|---|
| effective terminal positive verdict already on bus | ordinary retry / lifecycle entry | reconcile without semantic re-execution; exactly one submission-scoped pitch | round-1 `test_ack_timeout_after_verdict_write_reconciles_bus_before_retry_and_emits_one_pitch`, re-run green |
| effective terminal negative verdict already on bus | ordinary retry / lifecycle entry | reconcile without semantic re-execution; zero pitches/interventions | round-2 `test_ambiguous_negative_publication_reconciles_without_rerun`, re-run green |
| effective unresolved uncertain verdict already on bus | ordinary retry / lifecycle entry | reconcile without semantic re-execution; exactly one intervention, terminal escalation | round-2 `test_ambiguous_uncertain_publication_without_human_reconciles_without_rerun`, re-run green |
| effective positive/negative/unresolved uncertain verdict on bus, complete checkpoint artifacts survive | startup reconciliation | apply bus outcome; no runtime call; no artifact republication | **new** `test_startup_reconciliation_terminal_states_do_not_use_checkpointed_artifacts` (three subcases) |
| fresh effective positive/negative/unresolved uncertain verdict after redispatch | startup after death before outcome application | skip superseded first uncertain verdict, select fresh verdict, apply exactly its outcome without another run | **new** `test_post_redispatch_fresh_terminal_verdict_startup_reconciliation_matrix` (three subcases) |
| superseded uncertain verdict plus complete stale lifecycle/runtime/workdir/artifact set | human-approved post-resolution redispatch | stale checkpoint inert; fresh runtime execution mandatory | **new reproduction** `test_stale_checkpoint_after_resolution_is_inert_and_redispatch_executes_fresh` |
| superseded uncertain verdict, interrupted redispatched generation, no fresh verdict yet | startup reconciliation | do not fold superseded verdict into escalation; resume scheduled work | **new** `test_post_redispatch_unpublished_checkpoint_wins_over_stale_generation_without_third_run` asserts `scheduled` at second restart |
| stale superseded artifact and fresh unpublished current-generation artifact both survive | post-redispatch startup → checkpoint recovery | ignore stale generation, reuse fresh artifact, no third semantic run | **new** `test_post_redispatch_unpublished_checkpoint_wins_over_stale_generation_without_third_run` |
| unpublished captured artifact, initial unresolved generation | startup → checkpoint recovery | reuse captured artifact without re-running agent; publish one verdict/pitch | **new** `test_unpublished_current_generation_checkpoint_recovers_without_rerun` |
| publication truly absent; graceful failure cleanup removed artifact | ordinary retry | checkpoints alone insufficient; execute fresh work once more | **new** `test_truly_unpublished_graceful_failure_cannot_recover_cleaned_artifact_and_retries_fresh` |
| duplicate/premature resolution noise ordered before fresh verdict exists | post-redispatch crash recovery | noise neither rekeys nor invalidates current-generation checkpoint | **new** `test_early_noise_resolution_before_fresh_verdict_does_not_invalidate_current_checkpoint`; pure proof `test_generation_boundary_ordering_semantics` |
| repeated uncertain generations sharing one subject-idempotent intervention | repeated human redispatch | each resolution opens exactly the next generation; every redispatch executes until terminal verdict | round-2 `test_repeated_uncertain_generations_each_redispatch_reexecutes` plus new boundary ordering proof |
| post-redispatch fresh verdict write lands but acknowledgment is ambiguous | ordinary retry after redispatch | fresh generation still reconciles; no third execution | round-2 `test_ambiguous_verdict_after_redispatch_still_reconciles_without_third_run`, re-run green |
| positive/negative verdict followed by later resolution noise | every path | positive/negative terminality is never superseded | structural proof in `select_effective_gatekeeper_verdict` (only uncertain can be superseded), plus positive/negative startup and post-redispatch matrix tests |
| checkpoint lacks runtime `stop_reason`, lifecycle context, workdir, or verdict artifact | every trigger | not recoverable; normal fresh retry | structural proof: all MP-21 evidence requirements remain mandatory; gatekeeper cleaned-artifact requirement tested by the truly unpublished retry test |
| superseded uncertain × retry before local resolution consumption | lifecycle entry | bus causality, not local consumption state, controls: stale checkpoints inert | proof: boundary/effectiveness derive from ordered bus scan before recovery |
| audit/merger checkpoint recovery | all triggers | unchanged and outside gatekeeper supersession semantics | scope proof: only the gatekeeper recovery call passes `required_generation_boundary` |

No additional gatekeeper checkpoint/artifact reuse path was found. Mechanical zero-LLM verdicts do not create ACP runtime checkpoints and therefore cannot enter post-session recovery. Builder delivery recovery is a different lifecycle and has no intake uncertainty terminality.

## Mutation and reproduction evidence

1. The exact round-3 reproduction is now a committed regression test. Pre-fix it failed with `escalated != succeeded`; post-fix it passes and observes `runtime_calls == 2`, verdict sequence `[uncertain, buildable]`, exactly one pitch.
2. Mutation discipline was applied again: I temporarily restored `ai_factory_runtime/dispatcher.py` from pre-fix audit commit `a916f71`, ran the two central checkpoint/redispatch tests, then restored the fixed file byte-for-byte. Pre-fix result: **2/2 failed** — the exact reproduction and the mixed stale/fresh checkpoint test. Output: `.factory/evidence/mp25-corrections-r3/mutation-check-unfixed-dispatcher.txt`; procedure note: `mutation-check-note.json`.
3. Combined correction suites: **19/19 green** — 9 round-3 checkpoint/terminality tests + 5 round-2 redispatch tests + 5 round-1 ambiguous-publication tests. Output: `.factory/evidence/mp25-corrections-r3/correction-tests-output.txt`.
4. Full offline validation: `./validate.sh` **536/536 green** (`NO-NETWORK OFFLINE EVIDENCE: PASS`). Output: `.factory/evidence/mp25-corrections-r3/validate-output.txt`.
5. MP-20/MP-23 reproducibility artifacts are unchanged: all seven reference SHA-256 hashes match. Evidence: `.factory/evidence/mp25-corrections-r3/reproducibility-hashes.json` (`all_match: true`).

## Single-partition invariant

Terminality depends on Kafka log order. Read-only broker metadata verification shows both approved topics currently expose exactly partition `[0]`; evidence: `.factory/evidence/mp25-corrections-r3/broker-partition-metadata.json`.

The correction also enforces the invariant at dispatcher startup: metadata other than exactly partition `[0]` fails closed before reconciliation or job execution (`dispatcher.py:725-736`). The offline regression is `test_startup_validate_enforces_single_partition_ordering_invariant`. README now states the invariant precisely and prohibits multi-partition intake use (`README.md:83`).

## Store-loss documentation correction

README now states exactly the true boundary (`README.md:87`): the bus remains the terminality witness, but the local store is redispatch scheduling state. With an empty store, a redelivered original submission whose caused verdict/intervention already exists is generically `deduplicated`; no local record or pending redispatch execution is recreated. Thus correct supersession semantics survive process restart when the record exists, but redispatch liveness after store loss/consumer-group-state reset is not claimed.

## Scope accounting

Implementation/documentation surface changed only:

- `ai_factory_runtime/dispatcher.py` — generation-boundary selection, recovery filtering, single-scan projection, single-partition startup enforcement, comments/docstrings;
- `tests/test_mp25_checkpoint_terminality.py` — new offline fault-injection/matrix coverage;
- `README.md` — recovery invariant, partition invariant, honest store-loss boundary;
- `.factory/evidence/mp25-corrections-r3/` — correction evidence;
- this claim journal.

No builder, auditor, merger, contract, catalog, prompt, broker, or ingestion implementation changed. No broker mutation was performed; the partition check was read-only metadata inspection.

## Honest remaining windows / non-goals

1. The pre-existing scan-snapshot limitation remains: an acknowledgment-timeout write that becomes visible only after a scan high-watermark snapshot can defeat any scan-before-publish mechanism. Submission-scoped pitch idempotence remains the second line of positive-trigger defense. This was previously documented and is not claimed as theoretical distributed exactly-once semantics.
2. Singleton-dispatcher remains an operational invariant. Concurrent independent dispatchers against one intake topic are unsupported.
3. Store-loss/consumer-group-reset redispatch liveness is documented honestly but not redesigned; that broader question remains future shaping scope.
4. Any-resolution-means-redispatch semantics, including the pre-existing abandon-option aliasing, are unchanged and out of scope as instructed.
5. Append-log scan cost remains linear in bus history; accepted experiment-stage property, unchanged.
6. No live uncertain exemplar is created by this correction; offline fault injection remains the evidence for uncertainty/redispatch behavior, as in prior rounds.
