# Independent AUDIT — MP-25 corrections: intake gatekeeper trigger idempotence

**Verdict: REJECT**

I independently inspected the predecessor rejection (`.factory/journal/20261224-213810Z-audit-mp25-intake-gatekeeper.md`), the correction claim (`.factory/journal/20261224-215634Z-claim-mp25-corrections.md`), the approved pitch (`.factory/pitches/mp25-intake-gatekeeper.pitch.md`), the implementation diff, the correction tests, the operator documentation, and the reproducibility evidence. I ran the tests myself rather than trusting the Builder claim.

The specific duplicate-trigger correction is substantially implemented and its positive-path fault injection passes. The correction is nevertheless rejected because it introduces a new in-scope regression: **uncertainty escalation can no longer be re-dispatched after human resolution**. That directly perturbs the existing human-intervention machinery through which the approved pitch requires judgment calls to route.

## Blocking rejection finding

### C1 — Human-approved redispatch of an uncertain gatekeeper submission is swallowed by unconditional verdict reconciliation

Concrete failure path established by code inspection and reproduced empirically:

1. An `uncertain` verdict produces a `human_intervention.requested` fact whose explicit first option is “provide guidance and approve re-dispatch of the original submission” (`ai_factory_runtime/dispatcher.py:2704-2724`).
2. The pre-existing resolution machinery handles `human_intervention.resolved` by clearing the terminal escalation and scheduling the original trigger again with attempts reset (`ai_factory_runtime/dispatcher.py:566-578`, `ai_factory_runtime/store.py:172-184`). Existing regression coverage documents that this is intentional redispatch semantics (`tests/test_dispatcher.py:129-142`).
3. The correction inserted an unconditional bus-first scan at the start of every gatekeeper lifecycle (`ai_factory_runtime/dispatcher.py:2063-2121`). It does not distinguish an automatic retry after ambiguous publication from an intentional human-approved redispatch.
4. On the redispatched execution, that scan finds the old uncertain verdict caused by the same submission and returns a synthetic successful lifecycle result before secret loading, repository preparation, checkpoint recovery, or agent execution (`ai_factory_runtime/dispatcher.py:2070-2121`).
5. `execute_record` then applies the old uncertain outcome again (`ai_factory_runtime/dispatcher.py:2907-2930`). `publish_intervention_event_once` reuses the same intervention by causation/subject, so no new intervention is even created. The record returns to `escalated` with the same intervention id. The gatekeeper semantic runtime is never called. The offered resolution option is therefore impossible to execute: every re-dispatch loops back into the same escalation without new judgment or use of human guidance.

Independent reproduction artifact: `.factory/evidence/mp25-corrections/audit-resolution-redispatch-injection.json`. I drove the real `Dispatcher.handle_event`, `handle_resolution`, `execute_record`, store, reconciliation, and outcome-application paths against an ephemeral in-memory bus. Observed output:

```text
initial accept accepted
resolution resolution-applied status-after-resolution scheduled attempts 0
post-redispatch result escalated status escalated runtime_calls 0 same_intervention True intervention_count 1
last_failure intake gatekeeper returned uncertain; human intervention requested
```

The decisive facts are `runtime_calls 0` and `same_intervention True` after a resolution that correctly reset the record to `scheduled`/`attempts 0`.

**Why this rejects:** MP-25 requires uncertainty to route through the existing human-intervention machinery, and the gatekeeper's own intervention offers re-dispatch of the original submission. The correction makes that machinery circular for gatekeeper uncertainty. This is not pre-existing behavior: before the correction, clearing the escalation allowed the original submission to execute again. It is a new defect introduced by the otherwise necessary bus-first reconciliation.

**Required correction direction, not implementation:** reconciliation must distinguish ambiguous-publication retry recovery from intentional human redispatch. For example, a human-approved redispatch needs a distinct execution/causation boundary or an explicit bypass/rekeying of the prior-verdict reconciliation, while preserving duplicate protection for ordinary completion-emission retries. The correction needs an offline regression test that resolves a gatekeeper uncertainty intervention and proves that a new gatekeeper execution actually occurs while ordinary ambiguous-publication retries still reconcile.

## Verification of the original R1 correction — otherwise substantially positive

### 1. Bus-first retry reconciliation — implementation correct for ordinary retries

I read the implementation at `ai_factory_runtime/dispatcher.py:2063-2121` and the scan implementation at `ai_factory_runtime/dispatcher.py:636-670`.

- The causation key is correct for ordinary intake records. The verdict is constructed with `caused_by=triggering_event`, so its `causationid` is the submission id; the scan compares normalized UUIDs against that same submission/record key. The scan filters to compatible intake verdict fact types before comparing causation.
- The replay scanner reads all assigned partitions from low watermark to a high-watermark snapshot and raises on broker metadata, assignment, poll, timeout, or incomplete-partition failure (`ai_factory_events/consumption.py:281-380`). It does not silently accept a partial scan. Consequently reconciliation failure is genuinely fail-closed: the lifecycle returns `completion-reconciliation-failed` before secret loading, repository preparation, or agent launch (`ai_factory_runtime/dispatcher.py:2070-2076`).
- There is no intra-dispatcher thread race in this scan/publish sequence. `dispatcher.py` contains no threading/concurrent execution machinery; `run_forever` serially alternates `poll_once` and `process_one_due_job`, and `process_one_due_job` directly invokes `execute_record` (`ai_factory_runtime/dispatcher.py:3027-3048`). Cross-process racing is a separate deployment invariant discussed below.
- The inherent snapshot boundary is real: replay captures high watermarks when the scan starts. A write that becomes visible only after that snapshot cannot be seen by that scan. The correction claim is honest about this for verdict facts and uses subject-scoped pitch idempotence as the second line of defense.

### 2. Submission-scoped positive-trigger idempotence — ordinary initial/retry/crash windows pass

I read `_apply_gatekeeper_outcome` at `ai_factory_runtime/dispatcher.py:2638-2703`.

- The stable key is exactly `intake-build/<submission-id>` (`dispatcher.py:2657`), not a verdict UUID. Before publishing, the dispatcher scans the full bus and suppresses either the same subject or a pitch caused by the current verdict (`dispatcher.py:2658-2674`).
- Two independent positive verdict facts for one submission therefore share one trigger in the serial singleton deployment. This directly repairs the original R1 mechanism.
- I walked the important crash windows:
  - crash/retry after an ambiguous verdict write that is already bus-visible: retry reconciliation returns the existing verdict and no semantic rerun occurs;
  - first verdict publication truly absent: retry legitimately executes again and emits one verdict/pitch;
  - crash after verdict publication but before outcome application: startup/interrupted reconciliation reapplies the outcome and publishes one pitch;
  - crash after pitch publication but before local terminal store update: recovery sees the subject-scoped pitch and publishes zero additional pitches.

I independently reproduced the latter two recovery windows with the real store/reconciliation/outcome code. Output:

```text
A initial handle accepted
A pitches 1 newpub 1 status succeeded
B initial handle accepted
B pitches 1 newpub 0 status succeeded
```

Window A was a running record whose verdict had landed before outcome application; window B was a running record whose subject-scoped pitch had already landed before terminal store update.

### 3. Fault-injection tests — meaningful, though not exhaustive distributed-systems proof

I ran the correction tests myself:

```text
Ran 5 tests in 0.051s
OK
```

Adversarial reading of `tests/test_mp25_ambiguous_publication.py`:

- The injection is honest for the principal acknowledged-timeout mode being tested: the in-memory transport appends the fact to shared bus reality before raising `EventPublishError` (notably lines 49-61 and 268-276). It does not mock away dispatcher reconciliation, retry scheduling, event construction, store updates, scan filtering, or outcome application.
- Test doubles are confined to repository preparation, container execution, mediator, and network transport. Those are external boundaries; the publication outcome is exactly the injected fault. This is acceptable offline fault injection rather than validation theater.
- Scenarios 1 and 2 exercise the real persisted retry path. Scenarios 3 and 4 call `_apply_gatekeeper_outcome` directly; they are narrower unit-level outcome tests, but acceptable as complements because scenario 1 already covers the full positive retry boundary.
- The five scenarios cover the main matrix: landed ambiguous verdict, truly absent verdict, two distinct positive verdicts, landed ambiguous pitch, and unreadable bus. They do **not** cover the C1 human-resolution regression above, which is why it escaped.

### 4. Singleton-dispatcher invariant — precise for cross-process operation, reasonable at this stage

`README.md:79-81` is unusually explicit and honest about the deployment boundary:

- consumer groups are consumption machinery, not correctness proof;
- scan-then-publish is non-atomic across independent processes;
- the v1 substrate has no subject-uniqueness primitive;
- concurrent intake dispatchers/harnesses against one topic are unsupported;
- exactly one active dispatcher for a topic/catalog is required.

This is a reasonable experiment-stage invariant. It does not pretend that consumer groups or broker mechanics enforce singleton correctness. The wording “for a given event topic and actor catalog” is somewhat awkward because two different catalogs that both contain intake reactors would still be unsafe, but the following sentence plainly says concurrent dispatchers against the same topic are unsupported for intake.

### 5. Regression and reproducibility — pass

I ran `./validate.sh` myself:

```text
Ran 522 tests in 5.641s
NO-NETWORK OFFLINE EVIDENCE: PASS (all offline tests passed with Python-level network access hard-disabled)
OK
```

I independently spot-checked the reproducibility artifact hashes against committed files. All matched the claimed values:

- MP-20 usage raw: `aca2adb184a087914fad1d7ca13886fa8925bce19ff9e5a31e585da9055af66f`
- MP-20 usage summary: `6fd01ae88e59521f1c0c89788b3d2f38e5badd3a7211110213bceb7392f1eef6`
- MP-20 economics tables: `b4ebefd062bbb782adee0b3d58218df70536af8ea62e0fb830030790abcd5f4a`
- MP-23 behavioral chains: `f0fce02b3f1b7a03a0da62ab8add3146339624bb90bb9e64db904b445b87c504`
- MP-23 behavioral facts: `5053f5d4933c075ea96498e09f26e061295132f8593529c8bf576e5e0d102269`
- MP-23 behavioral surface: `c12a04efcfb44e256a140193bd41b0a808566f4827cb6bd205d85fee1f58d330`
- MP-23 distillation manifest: `f7bfe9bd008616e811214213856d970abc9f2bb10d78a1cc17bf38d7ab284c5c`

### 6. Scope accounting — clean

I inspected `git diff --name-only 504b818..HEAD`. The implementation correction touched only:

- `ai_factory_runtime/dispatcher.py`
- `tests/test_mp25_ambiguous_publication.py`
- `README.md`
- `.factory/evidence/mp25-corrections/`
- the correction claim journal

No builder, auditor, merger, contract, catalog, prompt, broker, or ingestion implementation was changed. The only behavior regression I found is inside the correction's own dispatcher lifecycle change (C1), not scope creep elsewhere.

## Residual concerns not used as the primary rejection basis

1. **Delayed-write exactly-once boundary.** Even under the singleton invariant, scan-then-publish is not a mathematical exactly-once primitive across time: an acknowledgment-timeout write that becomes visible only after a later scan snapshot can defeat any bus-scan idempotence mechanism, including the pitch-subject scan. The predecessor correctly said the original correction was not a demand for theoretical distributed exactly-once semantics, so I do not reject on that inherent substrate limitation. The README should nevertheless be read as an operational safety boundary, not a proof of impossible duplication under every adversarial broker/client timing.
2. **Store-loss/consumer-group-reset liveness remains a broader pre-existing design question.** A bus-visible completion can cause `handle_event` to deduplicate a redelivered trigger without creating local recovery state. That is outside this correction's diff and was not needed for this verdict, but gatekeeper post-verdict consequences make the assumption worth future shaper attention.

## Audit commands independently run

- `.venv/bin/python -m unittest tests.test_mp25_ambiguous_publication -v` — 5/5 green.
- `./validate.sh` — 522/522 green, offline network disabled.
- Ephemeral real-dispatcher injection of uncertainty resolution/redispatch — reproduced C1 (`runtime_calls 0`, same intervention reused, terminal loop).
- Ephemeral real-dispatcher crash-window checks for verdict-before-outcome and pitch-before-store-update — exactly one pitch in both windows.
- SHA-256 spot checks of MP-20/MP-23 reproducibility artifacts — all listed hashes matched.
- `git diff --name-only 504b818..HEAD` and diff inspection — no out-of-scope implementation surfaces touched.
