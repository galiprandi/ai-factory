# Audit MP-21 — crash resilience

**Verdict: REJECT**

Audit basis: approved pitch `.factory/pitches/mp21-crash-resilience.pitch.md`, builder claim `.factory/journal/20261224-000423Z-claim-mp21-crash-resilience.md`, preserved interim analysis, durability-layering addendum, source inspection, independent bus/GitHub reads, local forensic artifacts, and independent regression/reproduction runs. Builder claims were not trusted as evidence.

## Decisive rejection finding

The implementation does **not** satisfy pitch section 3.2 categorically: “Container death after successful capture must never invalidate completed work. Retry waste for post-completion death drops to zero by construction” (pitch lines 15–17). The builder git-delivery path implements checkpoint-first recovery, but the auditor and merger lifecycles do not.

Source proof:

- `_run_job_lifecycle` dispatches merger and audit actors before the git-enabled builder path (`ai_factory_runtime/dispatcher.py:756-761`).
- `_find_recoverable_git_execution` is invoked only in the git-enabled builder path (`dispatcher.py:787`); there is no analogous checkpoint recovery in `_run_merger_lifecycle` (`dispatcher.py:976`) or `_run_audit_lifecycle` (`dispatcher.py:1713`).
- Consequently, if the dispatcher process dies after an auditor/merger ACP `stop_reason` has been checkpointed but before the lifecycle registers/publishes its result, normal retry constructs a fresh job id and reruns the complete agent. The durable checkpoint is not consulted. That is full post-completion agent retry waste in an explicit post-session/pre-registration window.
- The builder claim honestly discloses exactly this residual at claim lines 113–116: auditor/merger dispatcher death in that window “may still cause bounded re-execution.” Honest disclosure does not make the missing behavior compliant. The pitch objective is violent process/container death at any point in the work lifecycle, and section 3.3 explicitly names the post-session pre-registration window. No actor-scoped narrowing was approved.

This also triggers the section-10 rejection criterion “post-completion death still causes full retry waste” (pitch line 63). The trigger is architectural and code-proven; it does not require waiting for another live chain to demonstrate the admitted rerun.

## Independent empirical verification performed

### 1. ACP teardown root-cause reproduction — genuine

I inspected `scripts/resilience/reproduce_acp_teardown.py` and the installed transport implementation in `.venv/lib/python3.14/site-packages/acp/transports.py`. The script uses the real `spawn_stdio_transport`, not a simulation. The transport closes stdin, waits `shutdown_timeout`, escalates to `terminate()`, waits again, then `kill()`s.

I independently reran the direct-process reproduction with `--no-docker` (no Docker mutation):

- elapsed: **1.005396082000516 seconds** with `shutdown_timeout=0.5`;
- return code: **-9**;
- `signalled: true`.

This matches the committed artifact's direct and docker-client measurements (`returncode=-9`, elapsed about 1.005s). The mechanism is genuinely demonstrated. The remaining uncertainty about why the Devin harness sometimes stays alive after `end_turn` is correctly bounded and is not a defect in the diagnosis.

Caveat: the runtime was also changed from `shutdown_timeout=0.5` to `5.0` (`ai_factory_runtime/runtime.py:431`), a relevant operational change not explicitly disclosed in the builder claim. This does not invalidate the MP-20 reproduction, because the reproduced mechanism used the prior 0.5s configuration, but it should have been disclosed.

### 2. Durability implementation — real for builder delivery, incomplete across actors

The checkpointing itself is real:

- `write_json_atomic` writes a complete temporary JSON file then `os.replace`s it (`runtime.py:54-69`), so process death cannot leave a torn final checkpoint (though see fsync limitation below).
- The terminal prompt response (`stop_reason` plus native usage) is captured and checkpointed before the ACP transport context teardown is entered (`runtime.py:467-480`).
- Post-capture teardown death is classified as teardown evidence rather than semantic session failure once the runtime returns (`runtime.py:514-552`, `dispatcher.py:108-116`).
- Builder delivery recovery reconstructs the same job identity and retained workdir from checkpoint plus credential-free delivery context (`dispatcher.py:668-734`).

The atomicity claim is valid for process/container death on a surviving filesystem. There is no file or directory fsync, so these artifacts are not power-loss/disk-flush durable in the stronger host-crash sense. That is outside the demonstrated injection scope and is honestly bounded by the durability addendum/builder limitation, but the word “durable” must continue to be read as process-crash durable, not host-power-loss durable.

The builder-path live evidence is strong, but the actor coverage defect above is decisive.

### 3. Live injection honesty — independently corroborated

I cross-checked the canonical exp06 chain against the raw bus, forensic artifacts, dispatcher log, local file mtimes, and live GitHub.

Violence:

- Container injections used `docker kill --signal=KILL` against exact `ai-factory-job-*` names (`scripts/resilience/live_kill_injection.py:179-201`).
- Dispatcher injections used `os.killpg(..., signal.SIGKILL)` (`live_kill_injection.py:154-177`).
- Both dispatcher injection records have `dispatcher_returncode=-9`.
- The killed builder and merger job artifacts show `exit_code=137` within approximately 0.1–0.3 seconds of the recorded kills. The container names and job ids match exactly.
- The missed exp05 mid-merge manual kill is explicitly recorded with docker returncode 1 and `violent=false`; it was not counted.

Timing and state:

- exp06 pitch is raw bus offset 99 at `2026-12-23T23:50:24.378554Z`.
- Mid-session builder kill: recorded 23:50:35.770878Z; checkpoint mtime 23:50:35.846; final artifact has `exit_code=137`, no `stop_reason`, 2 raw usage updates.
- Post-session dispatcher kill: recorded 23:51:56.972814Z; builder checkpoint mtime 23:51:56.900 contains `stop_reason=end_turn` and `totalTokens=15933`; no final `.json` existed then. The `.json` visible now has mtime 23:51:58.603 because recovery promoted the checkpoint.
- Mid-push dispatcher kill: recorded 23:51:58.730773Z; the recovered lifecycle still carries `recovery_prior_stage=delivery-push-started` for recovered attempt 4.
- Mid-merge kill: recorded 23:54:15.781457Z; merger attempt-1 artifact mtime 23:54:15.838, `exit_code=137`, no `stop_reason`, zero usage updates.
- Restart commands after crashes omit `--start-at-end`; the initial use occurred before pitch publication and the harness waited for end-position initialization. This part of the harness correction is real.

No sign of staged or coincidental timing was found. The evidence chain is internally and externally coherent.

Zero post-capture builder rerun:

- The dispatcher log has exactly one `git-job-prepared` for builder job `60e3e8f3-857f-43f9-8d0c-ab36dd7d8b27-attempt-2-860dffed`.
- Both post-crash recoveries log `git-job-post-session-recovered` with that same job id.
- No new builder job/container execution occurs after capture. Retry bookkeeping attempts 3/4 did not execute new agent work.
- Independent extraction over the ignored local run root found exactly five job rows: builder attempts 1–2, auditor attempt 1, merger attempts 1–2. There is no extra post-capture builder execution.

### 4. Bus, projection, and live GitHub consistency — verified independently

I independently replayed `ai-factory.events.v1` read-only through the approved consumer API.

exp05 raw bus facts:

- offset 95 pitch `adcdaca5-b3ee-430c-bd33-30bc873b7f67`
- offset 96 implementation `b242b67a-a4fa-4ba0-893a-d3a56bc6322b`
- offset 97 audit `e81087a0-09b5-4d42-8bae-f8ef23b06d85`
- offset 98 merge `b9bfe28b-a142-4880-94f9-34806b71035b`

exp06 raw bus facts:

- offset 99 pitch `60e3e8f3-857f-43f9-8d0c-ab36dd7d8b27`
- offset 100 implementation `9b7dc1da-605d-4fa2-8efd-35597db1da1f`
- offset 101 audit `6d73c2c9-5ad0-4ecc-a137-30962154d51b`
- offset 102 merge `cec1f3c9-25a5-48f7-98b9-54531d0bff3d`

Exactly one implementation, one audit, and one merge fact exists for each chain. No duplicate completion facts were found.

I independently hydrated live GitHub state through the credentialed adapter without exposing secret material:

- PR #19: closed/merged; head `362fc84cd37bc8933950d55641459b20546048ef`; merge commit `72eb7fe8c0f583976623adbd51e2c0871140da52` — matches bus.
- PR #20: closed/merged; head `4baecb934257b5fffd8f545ee3d1a411ea4d300f`; merge commit `d4d97772087e61480d38f96950538a1a48beb9ed` — matches bus.

No double merge or duplicate PR/head inconsistency was observed. The projection rows in evidence agree: each chain has 4 valid events, 0 invalid/unknown, terminal state `merged`.

### 5. Measurement coverage — claim matches implementation

`ai_factory_runtime/usage.py` explicitly treats `UsageUpdate.used` as context occupancy and does not synthesize missing token totals. `scripts/economics/extract_usage_evidence.py:82-90` uses checkpoint artifacts only when no final job artifact exists, avoiding double counting; raw `usage_updates` are copied at lines 152–163.

Independent extraction over the exp06 run root produced:

- builder attempt 1: no prompt usage, 2 raw usage updates, null token total;
- builder attempt 2: prompt usage present, 10 raw usage updates;
- merger attempt 1: no prompt usage, 0 raw usage updates;
- completed merger/auditor attempts: normal prompt usage present.

This honestly narrows but does not close measurement coverage. The pre-first-usage-update window remains explicitly unmeasured. The measurement claim does not exceed evidence.

### 6. Regression and MP-20 reproducibility — independently reproduced

I ran `./validate.sh` myself:

- **463 tests**, OK in 5.726s;
- offline no-network evidence PASS.

I independently reran the MP-20 extraction and economics derivation:

- `acp-usage-raw.jsonl` SHA-256 reproduced exactly: `aca2adb184a087914fad1d7ca13886fa8925bce19ff9e5a31e585da9055af66f`;
- `acp-usage-job-summary.json` SHA-256 reproduced exactly: `6fd01ae88e59521f1c0c89788b3d2f38e5badd3a7211110213bceb7392f1eef6`;
- `economics-derived-tables.md` byte comparison: identical (`cmp` exit 0), SHA-256 `b4ebefd062bbb782adee0b3d58218df70536af8ea62e0fb830030790abcd5f4a`;
- `economics-analysis.json` identical after removing only `generated_at`.

### 7. Portability — honestly bounded, with inherent disk caveat

I grepped the changed runtime/dispatcher/delivery/adapter/resilience machinery for `systemd`, hostname/machine-id keying, machine-local locking, `flock`/`fcntl`, and related dependencies. No systemd dependency, host identity keying, or machine-local lock protocol exists in the recovery machinery.

The recovery mechanisms are portable in the narrow sense claimed: bus replay, JSON checkpoints, persisted retry state, idempotent re-execution, remote ref/PR terminality reads. The claim correctly limits verification to local Linux/native Docker and does not claim Kubernetes/rootless/remote Docker/macOS/Windows execution.

The important honest boundary remains: plain local checkpoint files only survive if the deployment preserves that filesystem. A k8s pod without a persistent volume is outside demonstrated evidence. This was disclosed and is consistent with the durability-layering addendum, so I do not treat it as a hidden host coupling. `host.docker.internal` and Docker execution are substrate couplings of the existing actor runtime, not newly introduced recovery truth; nevertheless they reinforce that only the tested substrate is proven.

## Section-3 behavior scoring

1. **SIGKILL root-cause diagnosis — PASS.** Real transport reproduction; terminate/kill escalation demonstrated; residual agent-harness uncertainty honestly bounded.
2. **Completion durability fix — FAIL.** Real builder-path checkpoint/recovery exists, but auditor/merger post-capture dispatcher death can still cause complete agent re-execution; zero post-completion retry waste is not true by construction across the work lifecycle.
3. **Kill-injection evidence — PASS.** Four canonical injections were violent, landed at evidenced moments, chain recovered, no duplicate facts or double merge. The mid-session incomplete retries were correct bounded waste.
4. **Portability verification — PASS, bounded.** No host-specific recovery truth found; claim is properly restricted to the tested Linux/native-Docker/persistent-filesystem substrate.
5. **Measurement coverage improvement — PASS, bounded.** Raw partial usage is machine-visible; no synthetic totals; pre-first-update window honestly remains.
6. **Regression discipline — PASS.** 463 tests green independently; MP-20 usage/economics derivations independently byte-reproduced as claimed.
7. **README update — PARTIAL.** A crash-resilience section exists (`README.md:363-370`), but lines 365–367 state the recovery semantics unqualifiedly. Because checkpoint-first post-completion recovery is actually builder-specific, the operator-facing documentation overgeneralizes the implemented behavior.

## Section-10 rejection criteria checklist

- “Any injection is graceful rather than violent” — **not triggered** for counted canonical evidence. The exp05 missed kill is marked `violent=false` and excluded.
- “Any duplicate fact or double-merge occurs in evidence without being reported as a defect” — **not triggered**; no duplicates observed.
- “Post-completion death still causes full retry waste” — **TRIGGERED architecturally** for auditor/merger dispatcher death in the post-capture/pre-registration window. This is decisive.
- “Recovery semantics depend on host-specific mechanisms” — **not triggered** within the honestly bounded substrate.
- “The measurement coverage claim exceeds evidence” — **not triggered**.
- “Any chain ends in inconsistent state (bus vs projection vs GitHub) without detection” — **not triggered**; exp05/exp06 are coherent across all three.

## Secondary findings for correction

1. Implement auditor and merger checkpoint-first post-capture recovery or narrow the approved pitch explicitly through reshape. Publication/recovery windows must use the already checkpointed terminal ACP result rather than rerun the agent.
2. Correct README wording to distinguish generic runtime capture semantics from builder-only checkpoint-resumed delivery until auditor/merger recovery exists.
3. Disclose and justify the `shutdown_timeout` change from 0.5s to 5.0s, or separate it from the durability evidence narrative.
4. The live canonical artifacts do not contain `stage_history`; that field was added in the same late evidence commit after the live run. Current code is additive and the discrepancy does not invalidate the injections, but future evidence claims should distinguish code-current behavior from artifacts generated before the instrumentation change.
5. If host power-loss durability is ever in scope, `write_json_atomic` needs file/directory fsync ordering and fresh evidence. For the present process/container-death scope this is a disclosed limitation, not the rejection basis.

## Required next step

Return to Builder for correction of the auditor/merger post-capture recovery gap and documentation/claim corrections, then independent re-audit. Because this changes approved behavioral scope implementation, no reshape appears necessary if the Builder implements the originally approved categorical semantics rather than narrowing them.
