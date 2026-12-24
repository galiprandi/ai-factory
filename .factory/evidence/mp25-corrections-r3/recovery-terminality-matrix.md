# MP-25 round-3 recovery × terminality interaction matrix

This artifact enumerates the complete gatekeeper recovery/reuse matrix closed by the round-3 correction. “Reuse” has three distinct surfaces:

1. **bus reconciliation** — reuse an already published verdict fact instead of executing;
2. **post-session checkpoint recovery** — reuse a captured but not yet published agent artifact through MP-21 durable lifecycle/runtime checkpoint evidence;
3. **post-execution completion verification** — select the effective published verdict after a lifecycle returns.

Startup reconciliation is a separate trigger/path that folds bus-visible terminal facts into store state; it never reads workdir artifacts directly. Every non-startup execution enters the same lifecycle gate ordering: bus terminality scan → secret/preparation boundary → checkpoint recovery → fresh preparation/execution. Therefore trigger-specific lifecycle behavior is either tested directly or follows by that ordering proof.

## Exhaustive cell walk

| terminality / artifact state | trigger / path | required behavior | verification |
|---|---|---|---|
| effective terminal **positive** verdict already on bus | ordinary retry / lifecycle entry | reconcile without semantic re-execution; exactly one submission-scoped pitch | round-1 `test_ack_timeout_after_verdict_write_reconciles_bus_before_retry_and_emits_one_pitch`, still green in `correction-tests-output.txt` |
| effective terminal **negative** verdict already on bus | ordinary retry / lifecycle entry | reconcile without semantic re-execution; zero pitches/interventions | round-2 `test_ambiguous_negative_publication_reconciles_without_rerun` |
| effective **unresolved uncertain** verdict already on bus | ordinary retry / lifecycle entry | reconcile without semantic re-execution; exactly one intervention, terminal escalation | round-2 `test_ambiguous_uncertain_publication_without_human_reconciles_without_rerun` |
| effective positive/negative/unresolved-uncertain verdict already on bus, complete checkpoint artifacts also survive | startup reconciliation | apply the bus outcome; no runtime call; no artifact republication | round-3 `test_startup_reconciliation_terminal_states_do_not_use_checkpointed_artifacts` covers all three terminality states |
| fresh effective positive/negative/unresolved-uncertain verdict after a redispatch | startup reconciliation after death before outcome application | skip the superseded first uncertain verdict, select the fresh verdict, apply exactly its outcome without another run | round-3 `test_post_redispatch_fresh_terminal_verdict_startup_reconciliation_matrix` covers all three fresh terminality states |
| superseded uncertain verdict with complete stale lifecycle checkpoint + runtime checkpoint + workdir artifact | human-approved post-resolution redispatch | stale checkpoint is inert; fresh runtime execution is mandatory | round-3 `test_stale_checkpoint_after_resolution_is_inert_and_redispatch_executes_fresh`; fails pre-fix in `mutation-check-unfixed-dispatcher.txt` |
| superseded uncertain verdict, interrupted redispatched generation, no fresh verdict yet | startup reconciliation | do not fold the superseded verdict into escalation; resume scheduled work | round-3 `test_post_redispatch_unpublished_checkpoint_wins_over_stale_generation_without_third_run` asserts `scheduled` at the second restart |
| stale superseded artifact and fresh unpublished current-generation artifact both survive | post-redispatch startup → checkpoint recovery | ignore stale generation, reuse fresh current-generation artifact, no third semantic run | round-3 `test_post_redispatch_unpublished_checkpoint_wins_over_stale_generation_without_third_run`; pre-fix mutation fails before the fresh run even occurs |
| unpublished captured artifact, initial unresolved generation | startup → lifecycle checkpoint recovery | reuse captured artifact without re-running the agent; publish one verdict and one pitch | round-3 `test_unpublished_current_generation_checkpoint_recovers_without_rerun` |
| publication truly absent; graceful failure cleanup removed the workdir artifact | ordinary retry | runtime/lifecycle checkpoints alone are insufficient; execute fresh work once more | round-3 `test_truly_unpublished_graceful_failure_cannot_recover_cleaned_artifact_and_retries_fresh` |
| duplicate/premature resolution noise ordered before the fresh verdict exists | post-redispatch crash recovery | noise does not rekey the current generation or invalidate its checkpoint | round-3 `test_early_noise_resolution_before_fresh_verdict_does_not_invalidate_current_checkpoint` plus pure ordering proof `test_generation_boundary_ordering_semantics` |
| repeated uncertain generations sharing one subject-idempotent intervention | repeated human redispatch | each resolution opens exactly the next generation; every redispatch executes until a terminal verdict | round-2 `test_repeated_uncertain_generations_each_redispatch_reexecutes`; generation-key ordering covered by round-3 `test_generation_boundary_ordering_semantics` |
| post-redispatch fresh verdict write lands but acknowledgment is ambiguous | ordinary retry after redispatch | retry protection still applies to the fresh generation; no third execution | round-2 `test_ambiguous_verdict_after_redispatch_still_reconciles_without_third_run` |
| positive/negative verdict followed by any later resolution noise | every path | positive/negative terminality is never superseded | proof in `select_effective_gatekeeper_verdict`: only `data.verdict == "uncertain"` is subject to supersession; startup/post-redispatch terminal matrices empirically cover positive and negative selection |
| checkpoint candidate lacks runtime `stop_reason`, lifecycle context, workdir, or verdict artifact | every trigger | not recoverable; fresh execution/retry semantics | structural proof in `_find_recoverable_session_execution`: all four durable evidence requirements are mandatory before candidacy; round-3 cleaned-artifact test covers the verdict-artifact requirement in the gatekeeper lifecycle |
| superseded uncertain × “ordinary retry” before the resolution is consumed | lifecycle entry | causally identical to post-resolution execution even if local consumption is pending: the ordered bus witness supersedes the old verdict, so stale checkpoints are inert | proof: generation boundary and effective verdict derive from bus order, not from local resolution-consumption state; the lifecycle always scans before recovery |
| audit/merger checkpoint recovery | all triggers | outside this matrix and unchanged: those actors have no gatekeeper uncertainty supersession semantics | scope proof: `required_generation_boundary` is passed only by the gatekeeper call site; audit/merger calls retain MP-21 behavior |

## Invariant closure proof

1. `select_effective_gatekeeper_verdict` remains the sole terminality selection rule: positive/negative are always effective; uncertain is effective until a same-intervention resolution appears later in single-partition bus order.
2. `select_gatekeeper_redispatch_boundary` is a projection of that same ordered history. The first resolution after an active unresolved uncertain verdict opens the next generation. Noise while no uncertain verdict is active cannot rekey a generation because it cannot supersede a verdict that does not yet exist.
3. New gatekeeper lifecycle checkpoints persist `generation_boundary_event_id` before container execution. Legacy generation-zero checkpoints have no field and therefore match only boundary `None`.
4. MP-21 recovery filters candidates by both durable-evidence requirements and exact nullable generation-boundary equality. Consequently a checkpoint may be reused only for the generation that bus terminality says is current.
5. The lifecycle obtains effective verdict and generation boundary from one bus scan and performs that scan before recovery. If any effective verdict exists, recovery is never reached. If no effective verdict exists because the prior uncertain verdict was superseded, same-generation recovery remains available but stale-generation artifacts are inert.
6. Single-partition ordering is now enforced at dispatcher startup (`partition ids == [0]`), so “later in bus order” is a causal ordering witness rather than a cross-partition approximation.

## Explicit non-claims

- A late-landing ambiguous write outside a scan high-watermark snapshot remains the previously documented substrate limitation; scan-then-publish is not theoretical distributed exactly-once semantics.
- Store loss does not recreate redispatch liveness. README now states exactly the observed deduplication behavior.
- Any-resolution-means-redispatch, including the pre-existing abandon-option aliasing, is unchanged and out of correction scope.
- Append-log scans remain linear in bus history; this experiment-stage performance property is unchanged.
