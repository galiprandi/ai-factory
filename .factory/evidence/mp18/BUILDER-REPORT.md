# MP-18 builder completion report — end-to-end self-experiment: sustained autonomous operation

This is an implementation claim, not acceptance evidence. Per custody rules the working tree is left **uncommitted**; nothing was pushed, no PR opened in this repository, no history rewritten.

## Scope executed

1. **Correction A** — workflow-runs check consumption: `ai_factory_github/adapter.py` `read_check_states` re-implemented over the Actions workflow-runs API (fine-grained-PAT-compatible, `Actions:read`), superseding the MP-16/17 check-runs/commit-status implementation. Live-verified with the real factory PAT; evidence `.factory/evidence/mp18/correction-a-live-workflow-runs.json` plus — decisively — three live merger runs in the experiment window that consumed real CI state through this path with zero operator-credential substitution.
2. **Correction B** — dedup/escalation/merger-terminality robustness in `ai_factory_runtime/dispatcher.py` (+ `mediator.py`, `merger.py`): causal bus-output dedup of replayed inputs across restarts/consumer-group hops; startup reconciliation of interrupted records; causal-idempotent escalation publication, additionally chain-scoped by subject equality (covers duplicate audit facts for one implementation); merger already-integrated terminality gate.
3. **Projection coherence** (integration-critical correction disclosed in `.factory/journal/20261222-195829Z-evidence-mp18-projection-coherence-defect.md`): `ai_factory_events/work_projection.py` extended with `merge.completed`, `human_intervention.requested/resolved` folding and `merged`/`escalated` states; disposable-cache full-rebuild semantics unchanged.
4. **The sustained experiment itself**: three sudoku increments ingested serially through the real CLI (`event_cli.py ingest` → ingestion API → bus), full autonomous lifecycle, human role played only where the machinery escalated. The bus-derived account is `.factory/evidence/mp18/EXPERIMENT-ACCOUNT.md` — read it for the per-chain facts.

## Experiment result summary (all bus-verified)

| increment | chain root | window | outcome | human involvement |
|---|---|---|---|---|
| exp01 PWA shell | ce122522 | 19:56:55→20:10:54 (13m49s) | merged | merger escalation (service-worker cache semantics) → human manual squash merge PR #15 + resolution; convergence through already-integrated terminality gate |
| exp02 mistake counter | 92ec4125 | 20:13:16→20:18:49 (5m33s) | merged | zero — fully autonomous incl. machine squash merge PR #16 |
| exp03 pencil marks | e86f4ad3 | 20:21:19→20:32:13 (10m54s) | merged | zero — fully autonomous incl. machine squash merge PR #17 |

Zero retries, zero failures, zero duplicate interventions, zero correction cycles across the 35-minute window; all three chains project `merged`; repository main tip matches bus truth exactly (b917e881, d886f025, 4bc900ff in causal order).

## Files changed (working tree, uncommitted)

Modified:
- `README.md` — MP-18 hardened sustained-operation section, workflow-runs semantics, correction-B semantics, projection states, operator runbook.
- `ai_factory_github/adapter.py` — Correction A workflow-runs implementation.
- `ai_factory_runtime/dispatcher.py` — Correction B dedup/reconciliation/escalation-idempotence/terminality.
- `ai_factory_runtime/mediator.py` — in-job help-request idempotence.
- `ai_factory_runtime/merger.py` — already-integrated merge chain-walk.
- `ai_factory_events/work_projection.py` — merged/escalated projection coherence.
- `tests/test_dispatcher.py`, `tests/test_dispatcher_audit.py`, `tests/test_github_checks_merge.py`, `tests/test_merger.py`, `tests/test_work_projection.py` — regression coverage incl. F3 replay scenarios, escalation idempotence across restart, chain-scoped subject idempotence, already-merged terminality, projection terminal dominance.

New (untracked):
- `.factory/evidence/mp18/` — correction evidence, runtime logs, per-increment causal chains/audit records/merger verdicts/delivery receipts/projections, `EXPERIMENT-ACCOUNT.md`, this report.
- `.factory/journal/20261222-195829Z-evidence-mp18-projection-coherence-defect.md` — disclosed integration-critical correction.

## Test counts

- Deterministic suite: **454 tests, all passing** (~5.2s), captured in `.factory/evidence/mp18/unit-tests-post-corrections.txt` (453 before the final chain-scoped idempotence regression test was added; 454 final).
- Correction-B F3 regression evidence: `.factory/evidence/mp18/correction-b-f3-regression-tests.txt`.

## Honest deviations and disclosures

1. **Mid-experiment dispatcher restart** (20:09:36Z): the chain-scoped subject-idempotence hardening was identified and implemented while exp01's builder was already running; the dispatcher was restarted in a clean gap (no jobs in flight, committed consumer offsets, zero message loss/reprocessing) so exp01's resolution path and all of exp02/exp03 ran the final code. exp01's escalation itself was published by the pre-restart process — unobservable difference for what occurred (exactly one escalation, no duplicates), disclosed in the account.
2. **Human-performed merge for exp01**: the escalation resolution path is human-manual-merge by design; the `merge.completed` fact for exp01 was human-published through the generic CLI. Machine-executed merge evidence rests on exp02/exp03.
3. **No induced faults**: crash-reconciliation, consumer-group-hop dedup, and CI-failure correction loops were not exercised by live faults in the window — their evidence is deterministic regression tests only. The window ran clean; nothing was hidden.
4. **All-first-pass audits**: the semantic correction loop never fired; no claim is made beyond what the window shows.
5. Runtime processes (ingestion API, dispatcher) were stopped at 20:35:34Z after evidence capture; dispatcher state and workdirs retained under `.factory/dispatcher-state/mp18/` (gitignored) for inspection.
6. PAT handling: zero occurrences of the decrypted PAT anywhere in the working tree (verified by scan); all target-repo mutations used the factory PAT or operator gh auth for the single human merge; no secrets in the repository.

## Claims explicitly not made

- No claim that arbitration quality is good in general — only that both paths (auto-merge, escalate+resolve) executed correctly once each.
- No claim about correction loops, deadletters, or fault recovery beyond regression-test evidence.
- No claim of acceptance: audit of this work is a separate role.
