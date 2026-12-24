# MP-21 crash resilience — Builder implementation claim

**This is an implementation claim, not acceptance evidence. Independent audit is required.**

Approved scope: `.factory/pitches/mp21-crash-resilience.pitch.md`. This claim reports what was implemented and measured; it does not certify acceptance.

## 1. Root-cause diagnosis outcome

The post-completion SIGKILL pattern is now mechanically explained and locally reproduced. It is not treated as a power-loss host artifact.

Evidence:

- `scripts/resilience/reproduce_acp_teardown.py`
- `.factory/evidence/mp21/acp-teardown-reproduction.json`

The reproduction uses the installed ACP stdio transport itself with `shutdown_timeout=0.5` and a child that ignores stdin EOF briefly. In both the direct-process and docker-client cases the transport closes stdin, waits for the bounded shutdown interval, then escalates to kill: measured `returncode=-9` after about one second in the committed artifact. The docker reproduction also shows the daemon-side container can remain `running` after the attached docker CLI process is killed.

Diagnosis: the MP-20 `exit code 137 after end_turn` pattern is consistent with ACP transport teardown semantics, not with semantic agent failure. The agent returns the prompt response; the agent process then does not exit promptly on stdin close; the transport terminate/kill escalation destroys the attached process. Prior runtime ordering discarded the already-captured completion when that teardown death surfaced. The exact reason the Devin harness sometimes remains alive after `end_turn` remains inside the agent harness and was not opened in this MP; that residual uncertainty does not affect the durability ordering fix.

## 2. Durability and recovery implementation

Implemented in the runtime/dispatcher/adapter layer:

1. **Incremental execution checkpoints** — `ai_factory_runtime/runtime.py` now writes atomic per-job `<jobid>.checkpoint.json` artifacts as ACP session updates arrive. They retain protocol exchanges, session updates, usage accounting, lifecycle stage, and eventually the terminal prompt response. Checkpoint files are rewritten atomically and carry cumulative `stage_history` rather than silently overwriting the only evidence of prior stages.
2. **Completion before teardown** — the prompt response (`stop_reason` plus native `PromptResponse.usage`) is written to the checkpoint before the ACP transport context teardown is entered. `JobResult.session_completed` records that boundary. A nonzero/negative teardown exit after capture is preserved truthfully as process evidence but no longer invalidates the completed session; `teardown_death_after_completion` is explicit in the final job record.
3. **Checkpoint-first builder delivery recovery** — `ai_factory_runtime/dispatcher.py` reconstructs an interrupted git-delivery execution from the runtime checkpoint plus the serialized credential-free delivery context and retained workdir. A dispatcher killed after session capture but before local registration or completion-fact publication resumes deterministic delivery using the same `job_id` instead of rerunning the builder.
4. **Delivery uncertainty windows** — `finalize_delivery` now marks credential scan, push start/completion, PR open start/completion, and finalization in `<jobid>.lifecycle.json`. Push uses non-force re-execution plus remote ref reconciliation; PR opening uses existing-PR reconciliation; ambiguous state fails closed rather than inventing success.
5. **Merge terminality reconciliation** — the merger path uses live pull-request terminal state for exact-head already-merged recovery, records a `<jobid>.merge-window.json` across merge start/return/publication, and never performs a second merge mutation when live GitHub already proves the pinned head merged.
6. **Measurement custody** — the economics extraction recognizes incremental checkpoint artifacts when no final job record exists, while avoiding double-counting when both exist. Raw ACP usage updates in killed partial jobs therefore remain machine-visible consumption evidence rather than being dropped with the dead container.
7. **Operator documentation** — `README.md` now has an MP-21 crash-resilience section describing result durability, checkpoint-first recovery, idempotent remote reconciliation, evidence meaning, and the supported substrate boundary.

## 3. Live violent-injection evidence

Canonical automated chain: **experiment increment 06**, root event `60e3e8f3-857f-43f9-8d0c-ab36dd7d8b27`.

Primary artifacts:

- `.factory/evidence/mp21/live-exp06/live-kill-injection-evidence.json`
- `.factory/evidence/mp21/live-exp06/dispatcher.log`
- `.factory/evidence/mp21/injection-analysis.json`
- `.factory/evidence/mp21/live-chain-terminality-verification.json`

All four required injections in the canonical chain were real SIGKILLs and all are recorded with `violent=true`:

| window | exact violent action | observed state at kill | recovery behavior | terminal result |
|---|---|---|---|---|
| mid-session | `docker kill --signal=KILL` exact builder container `60e3e8f3-…-attempt-1-6fc4b39e` at 23:50:35Z | `acp-session-progress`, no `stop_reason`; 2 raw usage updates retained | correctly treated as incomplete work, bounded retry as attempt 2 | chain merged |
| post-session pre-registration | SIGKILL dispatcher process group 593300 at 23:51:56Z | `acp-session-result-retained`, `stop_reason` present, final registration absent | restart recovered the **same** builder job id/workdir at `delivery-prepared`; no new builder agent execution | chain merged |
| mid-push/delivery | SIGKILL dispatcher process group 603908 at 23:51:58Z | `delivery-push-started` | restart recovered the same job id at the push window; non-force push re-execution/reconciliation verified the expected remote head before PR delivery | chain merged |
| mid-merge arbitration | `docker kill --signal=KILL` exact merger container `6d73c2c9-…-attempt-1-805a08e0` at 23:54:15Z | `acp-session-progress`, no `stop_reason` | correctly treated as incomplete arbitration, bounded retry as merger attempt 2 | chain merged |

Terminality and uniqueness evidence:

- Bus scan for exp06: exactly one `pitch.approved`, one `implementation.completed`, one `audit.completed`, and one `merge.completed`; duplicate scan empty.
- Live GitHub verification for PR #20: closed/merged, pinned head `4baecb934257b5fffd8f545ee3d1a411ea4d300f` equals the implementation commit, merge commit `d4d97772087e61480d38f96950538a1a48beb9ed` equals the bus fact.
- The calibration chain exp05 also ended with exactly one implementation/audit/merge fact; PR #19 live terminality matches its bus merge fact. Cross-chain verification lives in `.factory/evidence/mp21/live-chain-terminality-verification.json`.
- Disposable-projection coherence was checked after both chains: `.factory/evidence/mp21/projection/mp21-chain-rows.jsonl` shows exp05 and exp06 each as `merged` with 4 valid events and 0 invalid/unknown events. The combined bus/projection/GitHub consistency artifact is `.factory/evidence/mp21/bus-projection-github-consistency.json` and records `consistent=true` for both chains.
- No double-merge was observed. Merge mutation idempotence is not inferred only from local state: the verification hydrated live GitHub PR terminal state through the credentialed adapter.
- Evidence credential scan: `.factory/evidence/mp21/evidence-credential-scan.json` found no plaintext PAT or git Basic-auth token bytes in committed MP-21 evidence.

### Post-completion retry-waste measurement

The decisive evidence is job-id continuity plus absence of a new builder execution after capture:

- the post-session kill occurred after `stop_reason` existed for builder job `60e3e8f3-…-attempt-2-860dffed`;
- both subsequent dispatcher restarts log `git-job-post-session-recovered` with that same `recovered_job_id`;
- delivery then completed from the retained workdir and exactly one implementation fact was published;
- therefore post-completion agent retry waste in this injection was **zero newly executed agent tokens**, not merely a lower estimate.

This does not mean the incomplete mid-session attempt was free. That attempt correctly retried because no terminal response existed. Its partial usage evidence is preserved as raw ACP usage-update notifications.

## 4. Measurement coverage result

Closed or honestly bounded:

- killed mid-session jobs now retain incremental checkpoints and raw `usage_update` notifications in machine-scannable job artifacts;
- exp06 builder attempt 1 had 2 retained usage updates when killed;
- the exp05 calibration auditor attempt had 18 retained usage updates when manually killed mid-session;
- the extraction pipeline can scan checkpoint-only artifacts without double-counting final records.

Honest bound: when `PromptResponse.usage` is absent, the factory still does **not** synthesize a cumulative token total or dollar cost from `UsageUpdate.used`; that value is context/update evidence, not a proven final turn-consumption measure. A death before the first usage update also remains unmeasured — exp06 merger attempt 1 died before any usage update, so any consumption in that sub-8-second window has no ACP measurement artifact. The invisible-consumption window is therefore narrowed and explicitly bounded, not falsely claimed closed.

## 5. Calibration-chain deviations and harness corrections

Experiment increment 05 (`adcdaca5-b3ee-430c-bd33-30bc873b7f67`) was retained as calibration evidence under `.factory/evidence/mp21/live-exp05/`, not used as the canonical automated proof.

Three honest deviations occurred there:

1. The first harness version computed container age from `checkpoint_updated_at_unix`, so active sessions never aged enough for automatic mid-session injection. I manually killed the auditor container mid-session instead; the successful docker SIGKILL and pre-kill summary are committed. The harness was then corrected to track first-seen session time.
2. A manual mid-merge kill attempt in exp05 missed because the merger had already completed; the artifact records `violent=false`. It is not counted as injection evidence. The corrected canonical exp06 run performed the real mid-merge SIGKILL automatically.
3. The first harness passed `--start-at-end` on every dispatcher restart. After a crash, that could position the consumer past causal facts published while the dispatcher was dead. This happened in exp05 and required an explicit operator recovery restart, documented in `manual-injections/operator-recovery-restart.txt`. The harness was corrected: end-positioning is used only for first onboarding, never crash recovery. Canonical exp06 restart commands in the committed evidence omit `--start-at-end` after injections.

These defects are evidence artifacts too; they were not hidden or rewritten. The canonical exp06 chain ran after correction and required no manual recovery intervention.

## 6. Portability verification

Artifact: `.factory/evidence/mp21/portability-verification.json`.

Verified substrate facts: Linux x86_64 host, Docker Engine 29.10.1/native overlayfs, local actor images present, broker readable through the configured bootstrap servers, and the factory PAT decrypts through sops without exposing secret material.

Recovery design review found no systemd dependency, no hostname/machine-identity keying, no host-local locking protocol, no Redpanda administration/mutation dependency, and no reliance on process identity surviving death. The mechanisms are portable primitives: bus replay, JSON state/checkpoint files, idempotent re-execution, retained credential-free workdirs, and live GitHub terminality reads.

Portability limitation is explicit: this was verified on the supported local Linux/native-Docker substrate only. It was **not** executed under Kubernetes, Coolify, rootless Docker, remote Docker, macOS, or Windows. Moreover, plain checkpoint files survive process/container death only if the deployment preserves the filesystem that contains them; a pod/host loss without a persistent volume is outside the demonstrated evidence.

## 7. Regression and reproducibility evidence

- `./validate.sh` green — `.factory/evidence/mp21/final-validate.txt`: **463 tests**, OK, offline no-network evidence PASS.
- Repeated unittest artifact — `.factory/evidence/mp21/final-unittest-463.txt`: 463 tests OK.
- MP-20 economics reproducibility — `.factory/evidence/mp21/mp20-economics-reproducibility.json`: usage raw/summary byte-identical, economics tables byte-identical, analysis identical except `generated_at`.

## 8. Limitations and non-claims

- No full host power-loss or disk-loss injection was performed. The evidence covers violent factory process/container death, not destruction of the machine or filesystem.
- Dispatcher restart is operator/harness-initiated. The factory does not self-heal or run a supervisor.
- Post-capture no-rerun recovery is implemented for the builder git-delivery path required by the injection evidence. Auditor/merger container teardown after capture is logically protected by the generic `session_completed` runtime semantic once the runtime returns, but dispatcher death in their narrow post-capture/pre-registration window is not checkpoint-resumed in the same way and may still cause bounded re-execution. This is a residual scope limitation, not hidden.
- Kafka consumer-group rejoin after repeated SIGKILLs can introduce tens of seconds of recovery latency. The chain recovered; no latency guarantee is claimed.
- No host-specific resilience mechanism was introduced, but no second infrastructure substrate was executed.
- The additional exp06 increment was required as a fresh live substrate after the exp05 calibration chain; both chains were real merged increments and are fully accounted in bus/GitHub evidence.

## 9. Commits

Implementation/evidence commits through this claim:

- `3378878` — predecessor analysis preserved
- `4c28d6e` — durability layering rationale
- `93afe1f` — durable ACP session checkpoints
- `1a16ed7` — durable delivery and merge-window recovery
- `7f09dd6` — ACP teardown kill-escalation reproduction
- `89f6ae7` — live kill-injection harness and substrate
- `1cd139b` — live SIGKILL recovery evidence and portability review

The completion claim itself is journalized in this file. Independent audit must decide whether the evidence satisfies the approved pitch.
