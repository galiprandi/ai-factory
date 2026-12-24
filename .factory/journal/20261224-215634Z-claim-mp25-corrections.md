# Implementation CLAIM — MP-25 corrections: intake gatekeeper trigger idempotence

This is an implementation claim, not acceptance evidence. It corrects exactly the blocking finding R1 in `.factory/journal/20261224-213810Z-audit-mp25-intake-gatekeeper.md`. An independent auditor must verify the claim empirically against the approved pitch `.factory/pitches/mp25-intake-gatekeeper.pitch.md` and the rejection audit.

## Invariant design chosen

The correction uses both halves of the auditor-adjudicated direction:

1. **Checkpoint/bus-first retry reconciliation.** Every gatekeeper execution now begins by replaying bus reality and looking for an `intake.verdict_recorded` completion caused by the stable submission/record key, before credential use, repository preparation, checkpoint recovery, or any agent execution (`ai_factory_runtime/dispatcher.py:2063-2121`). If that verdict exists, the attempt performs zero marginal agent work and returns through the ordinary successful completion path, where `_apply_gatekeeper_outcome` is applied once. If the reconciliation scan itself cannot complete, the attempt fails closed as `completion-reconciliation-failed`; it does not prepare a repository and does not launch an agent.
2. **Submission-scoped positive-trigger idempotence.** The positive trigger key is now the stable subject `intake-build/<submission-id>`, not the ephemeral verdict id (`ai_factory_runtime/dispatcher.py:2649-2703`). Before publishing a positive trigger, the dispatcher rescans the bus for any `pitch.approved` with that subject (and retains causation compatibility for the current verdict). Therefore, even if ambiguous publication plus retry timing produces two distinct positive verdict facts for one submission, those distinct verdict ids cannot each mint a distinct positive trigger inside the supported deployment invariant.

The invariant claimed is deliberately precise:

> For one intake submission, at most one positive-trigger `pitch.approved` fact is emitted under ambiguous publication and retries, within the documented singleton-dispatcher deployment invariant.

This does **not** claim that duplicate verdict facts are impossible in every delayed-write race. If an acknowledgment timeout occurs while the write is still in flight and a later reconciliation scan honestly cannot yet see it, a retry may execute before that late write appears. The second line of defense — submission-scoped positive-trigger idempotence — is what preserves the no-duplicate-construction invariant in that window. The correction does not hide this distributed-systems reality.

## Before/after failure-window analysis

### Before the correction

The blocking window established by the audit was:

1. `EventPublisher.publish` can fail after an uncertain broker outcome; the producer itself states that acknowledgment timeout means the publish outcome is unknown.
2. `_run_gatekeeper_lifecycle` converted that exception into `completion-emission-failed` and cleaned the workdir. The persisted retry machinery later re-entered `execute_record`/the lifecycle without first reconciling whether the ambiguously published verdict had become bus reality.
3. The retry could perform a fresh semantic judgment and create a second independent verdict fact for the same submission. Because verdict event ids are fresh UUIDs, positive-trigger dedupe keyed only by `causationid == current verdict id` was not a stable submission-level idempotence boundary.
4. Once two positive verdict facts existed for one submission, application of those outcomes could produce distinct `pitch.approved` facts and therefore duplicate construction. The internal serial loop did not answer the separate cross-process race either: two dispatcher processes with different consumer groups could both pass scan-then-publish before either result became visible.

### After the correction

The same window is interrupted at two independent points:

1. A retry first asks the bus whether a completion caused by the submission already exists. A visible ambiguously published verdict is folded into terminal processing without repository preparation or semantic re-execution. Failure to verify the bus is itself a visible fail-closed retryable failure, never permission to run blindly.
2. Even if the write lands after that honest scan and a second verdict is produced, positive-trigger publication is keyed by the stable submission subject. The second outcome application observes the existing subject-scoped `pitch.approved` and reuses it rather than publishing another.

The remaining distributed-systems boundary is explicit rather than implicit: scan-then-publish is not atomic across independent processes, and the v1 event system has no broker-enforced subject uniqueness primitive. Consequently cross-process exactly-once positive triggering is impossible to prove with this mechanism alone. The repository now documents a hard operational invariant instead of falsely claiming otherwise: exactly one active dispatcher process for a given event topic and actor catalog (`README.md:79-81`, especially the explicit invariant at line 81). Concurrent intake dispatchers or concurrent live harnesses against the same topic are unsupported. This documentation choice is deliberate; a distributed lock or broker-side uniqueness redesign would be a reshape, not a minimal correction.

## Fault-injection evidence

Primary artifact: `.factory/evidence/mp25-corrections/ambiguous-publication-fault-injection.json`.

The injection is honest about the failure being tested: the in-memory transport first appends the relevant fact (verdict or positive pitch) to shared bus reality and only then raises `EventPublishError` as an unknown acknowledgment outcome. The dispatcher's real retry scheduling, bus reconciliation, outcome application, event construction, store updates, and trigger publication logic execute unmocked. Test doubles are confined to external boundaries not under test: repository acquisition, the container runtime, mediator socket, and network transport.

Five offline tests in `tests/test_mp25_ambiguous_publication.py` passed:

1. `test_ack_timeout_after_verdict_write_reconciles_bus_before_retry_and_emits_one_pitch` — the first positive verdict write lands but its acknowledgment is reported unknown. First execution schedules a retry. The persisted retry path performs no second repository preparation and no second semantic agent run; exactly one intake verdict exists, exactly one `pitch.approved` exists, and the record terminates `succeeded` with a durable reconciliation job log.
2. `test_publication_that_truly_failed_retries_once_and_still_emits_one_verdict_and_pitch` — fail-safe inverse: when the first publication truly never reaches the bus, the retry does execute the agent again. The end state still has exactly one verdict and exactly one pitch.
3. `test_two_independent_positive_verdicts_share_one_submission_scoped_pitch_trigger` — with two distinct positive verdict ids already present for one submission, the first outcome creates the trigger and the second is suppressed by the stable `intake-build/<submission-id>` subject; exactly one `pitch.approved` exists.
4. `test_ambiguous_positive_pitch_write_is_reused_when_outcome_reapplied` — the positive pitch write itself lands but its acknowledgment is reported unknown; reapplying the outcome observes the landed subject-scoped bus fact and emits no second pitch.
5. `test_unverifiable_bus_reconciliation_fails_closed_before_agent_or_preparation` — injected replay failure prevents blind execution: no preparation, no agent, visible `completion-reconciliation-failed`.

These are offline fault-injection tests as required by the audit. No live broker mutation or new live semantic construction was performed for this correction round.

## Singleton-dispatcher analysis

Artifact: `.factory/evidence/mp25-corrections/singleton-dispatcher-invariant.json`.

The README now states the invariant and the reason plainly:

- Kafka consumer groups are consumption machinery, not a correctness proof; different group ids can consume the same submission independently.
- Scan-then-publish is non-atomic across processes.
- The v1 broker/event substrate has no subject-uniqueness primitive.
- Therefore concurrent dispatchers against one intake topic are unsupported; exactly one active dispatcher per topic/catalog is required.

This correction does not claim cross-process duplicate safety. It claims correctness under the now-explicit singleton invariant and fails to make any weaker hidden assumption.

## Regression and reproducibility evidence

- Full offline validation: **522 tests passed**; `NO-NETWORK OFFLINE EVIDENCE: PASS`. Output: `.factory/evidence/mp25-corrections/validate-output.txt`.
- MP-20 economics pipeline re-run into `/tmp/mp25corr-econ`: usage raw, usage summary, and economics derived tables byte-identical; analysis identical except `generated_at`. Artifact: `.factory/evidence/mp25-corrections/mp20-economics-reproducibility.json`.
- MP-23 behavioral distillation re-run into `/tmp/mp25corr-mp23`: all four outputs byte-identical. Artifact: `.factory/evidence/mp25-corrections/mp23-distillation-reproducibility.json`.
- Credential-shaped scan over `.factory/evidence/mp25-corrections`: zero findings. Artifact: `.factory/evidence/mp25-corrections/credential-scan.json`.

## Scope accounting and deviations

Changed implementation surface:

- `ai_factory_runtime/dispatcher.py` — gatekeeper retry reconciliation, submission-scoped positive trigger idempotence, and directly related comments/docstrings only.
- `tests/test_mp25_ambiguous_publication.py` — new offline correction fault-injection coverage.
- `README.md` — operator documentation of the positive-trigger idempotence boundary and singleton-dispatcher invariant.
- `.factory/evidence/mp25-corrections/` — correction evidence only.

No builder, auditor, merger, contract, catalog, prompt, broker, or ingestion behavior was changed. No live harness was rerun and no broker state was mutated. No reshape is claimed.

Honest limitations:

1. Singleton enforcement is operational documentation, not a distributed lock. Cross-process duplicate triggering is explicitly unsupported rather than claimed impossible.
2. A late-landing ambiguous write can still allow a duplicate semantic verdict judgment in the narrow scan-before-visibility window; the correction's invariant is limited to at-most-one positive trigger, not at-most-one verdict fact.
3. Fault injection is offline and transport-realistic at the publication boundary; it is not a new live Redpanda acknowledgment-timeout experiment. The audit requested offline fault-injection correction evidence, and no broader live scope was added.
4. Existing MP-25 evidence gaps unrelated to R1 (notably absence of a live semantic `uncertain` exemplar and small corpus strength) are unchanged and not hidden by this correction.
