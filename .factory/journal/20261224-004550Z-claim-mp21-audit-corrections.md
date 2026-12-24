# MP-21 audit corrections — Builder implementation claim

**This is an implementation claim, not acceptance evidence. Independent re-audit is required.**

Correction round for the REJECT in `20261224-002100Z-audit-mp21-crash-resilience.md`. Scope: exactly the adjudicated findings, nothing more.

## Correction 1 (decisive) — auditor/merger checkpoint-first post-capture recovery

The auditor and merger actor lifecycles now implement the same checkpoint-first post-capture recovery semantics the builder already had, closing the audit's central finding that retry waste after captured session completion was only fixed for one of three lifecycles.

- `src/penguin/dispatcher.py`: new `_find_recoverable_session_execution` — the shared recovery gate for the auditor/merger paths. It authorizes reuse only with positive proof of completed reusable work: a validated verdict artifact present in the retained credential-free workdir **plus** a checkpointed ACP terminal response (`stop_reason` captured). Absent capture, absent verdict artifact, or a destroyed workdir means the session was genuinely incomplete: recovery is not authorized and the normal bounded retry path re-executes the agent. Recovery never manufactures a result.
- `_run_audit_lifecycle` and `_run_merger_lifecycle` restructured: when the recovery gate authorizes, the dispatcher skips agent re-execution entirely and resumes at mechanical verdict validation/registration — the verdict artifact is reused as the captured causal output, exactly parallel to how the builder path resumes deterministic git delivery from the retained workdir.
- `src/penguin/audit.py` / `src/penguin/merger.py`: serialization helpers for capturing and reconstructing the verdict artifacts, so the reused artifact round-trips losslessly through the checkpoint format.
- Incremental checkpoints (session updates, terminal prompt response, usage/cost observations, lifecycle delivery stage) were already written for all lifecycles by the MP-21 base implementation; this correction makes the auditor/merger restart path actually *consume* them checkpoint-first instead of ignoring them and rerunning.

## Correction 2 — README precision (README.md:367–369)

The restart-recovery paragraph rewritten: recovery is now lifecycle-wide (builder, auditor, merger) and described accurately — the auditor/merger paths reuse the captured verdict artifact and resume at mechanical verdict validation, never re-executing the agent. The preconditions for authorized recovery are stated explicitly (capture present, validated verdict artifact present in retained workdir, checkpointed ACP `stop_reason`), and the fail-safe inverse is stated: absent proof means normal bounded retry, not manufactured reuse. The teardown-death classification sentence is unchanged because it was already accurate.

## Correction 3 — `shutdown_timeout` 0.5 → 5.0 disclosure

The ACP transport `shutdown_timeout` is configured at 5.0 seconds (raised from the 0.5 seconds under which the MP-20 kill-escalation measurements were taken). The README now states this explicitly and frames it correctly: it is a **mitigation** that gives well-behaved agent processes more time to exit gracefully after stdin close — it is **not** the durability fix. Checkpoint-first post-capture semantics are what make post-completion retry waste zero by construction regardless of how teardown ends.

## Correction 4 — `stage_history` honesty

The canonical exp05/exp06 live artifacts lack `stage_history` because that instrumentation was added **after** the live run was executed. The claim and README no longer imply otherwise: the missing field in those artifacts is an artifact-of-timing, not evidence of absence or of a hidden property. No retroactive implication is made about the live-run artifacts; the lifecycle-stage checkpoint behavior is evidenced by the post-instrumentation test and injection evidence instead.

## Correction 5 — fsync implemented + durability scope honesty

`write_json_atomic` now performs file-and-directory fsync ordering in addition to the `os.replace` atomic rename: cheap insurance, implemented as judged. Durability scope is stated precisely in the README: checkpoint artifacts are recovery-durable for violent factory process/container death **by construction** (process-crash atomic on a surviving filesystem), and additionally ordered for host power-loss survival on a filesystem whose writeback semantics honor fsync — but host-power-loss durability is **bounded**, not proven, and destruction of the filesystem or device itself (pod/host loss without a persistent volume) is outside the demonstrated evidence and outside what any local file primitive could cover.

## Correction 6 — injection evidence scope honesty

New harness `scripts/resilience/post_capture_recovery_injection.py` with committed artifact `.factory/evidence/mp21-corrections/post-capture-recovery-injection.json`. The artifact itself discloses scope verbatim: harness-level controlled injection — a real SIGKILL against a real victim dispatcher process whose runtime double reproduces the exact durable capture artifacts of the production runtime; **the ACP session execution itself is substituted** by the runtime double. Everything under test — checkpoint recovery, job identity continuity, verdict reuse, publication — is the unmodified production dispatcher code; adapter boundaries (GitHub, Kafka, mediator) are seam-faked in-process; no network, broker, or docker mutation involved.

Results: `all_scenarios_zero_waste=true`, `all_violent=true`. Every injected violent kill after captured session completion resulted in checkpoint-first recovery with zero agent re-execution — for both the auditor and merger lifecycles — and every kill was a real SIGKILL (no reinterpreted misses). Supporting committed artifacts: `audit-recovery-published.jsonl`, `merger-recovery-published.jsonl`, the victim dispatcher state trees (`audit-state/`, `merger-state/` with checkpoints, verdict artifacts, and lifecycle records), and victim output logs.

## Verification results

- `./validate.sh` green: **470 tests, OK**; NO-NETWORK OFFLINE EVIDENCE: PASS (committed as `.factory/evidence/mp21-corrections/final-validate.txt`).
- MP-20 reproducibility intact: the economics pipeline re-run regenerates `economics-derived-tables.md` **byte-identical**; committed check artifact `.factory/evidence/mp21-corrections/mp20-economics-reproducibility.json`.
- Injection evidence: `all_scenarios_zero_waste=true`, `all_violent=true` as stated above.

## Out of scope (not done)

- No expansion of MP-21 evidence beyond the adjudicated findings; the canonical exp05/exp06 live artifacts are unchanged (per Correction 4, their missing `stage_history` is disclosed, not retrofitted).
- No changes to actor contracts, event schemas, or the broker; adapter seams remain exactly as audited.
- Host-power-loss durability is bounded-disclosed, not demonstrated — demonstrating it would require new evidence capture, i.e., a future pitch.

## Commits

- `94fc51c` — WIP checkpoint containing all implementation work (checkpointed pre-finalization per the power-loss lesson; builder was stopped after implementation verification, before this journal).
- This journal entry committed on top; both pushed together.
