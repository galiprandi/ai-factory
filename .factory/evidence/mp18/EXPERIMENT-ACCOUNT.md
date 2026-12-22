# MP-18 sustained-operation experiment account (bus-derived)

Experiment window: 2026-12-22T19:56:55Z → 2026-12-22T20:32:13Z (35 minutes, wall clock).
Every fact below is derived from the `ai-factory.events.v1` bus replay (`bus-tail-final.jsonl`, offsets 67–80 inclusive — the complete experiment slice), the dispatcher runtime log (`runtime/dispatcher.log`), the final projection (`projection-final.txt`), and the target repository state. Nothing here is narrative memory.

## Runtime posture

- Ingestion API: pid 1368000, port 18080, started 19:56 UTC, running the post-correction codebase.
- Dispatcher: group `ai-factory-actor-dispatcher-mp18`, state `.factory/dispatcher-state/mp18/`, `--start-at-end` initialization at offset 67 (fresh group). One planned operator restart at 20:09:36Z (pid 1368001 → 1420198, same group/state, committed offsets retained, no `--start-at-end` on restart) to load the final chain-scoped intervention-idempotence hardening that landed after the experiment had already started; the restart cost zero messages and zero reprocessing, and is disclosed here as the single operator intervention in the machinery itself.
- Serial posture throughout: never more than one job container at a time.

## Per-increment causal chains (complete, no gaps)

### exp01 — PWA shell — chain root `ce122522-5720-46f2-81e9-f98113f5ac51` — terminal state: merged (WITH human intervention)

| offset | time (UTC) | type | event id | caused by |
|---|---|---|---|---|
| 67 | 19:56:55 | pitch.approved.v1 | ce122522 | — |
| 68 | 20:02:45 | implementation.completed.v1 | 941a7f9a | ce122522 |
| 69 | 20:04:50 | audit.completed.v1 (pass) | efa3bcf0 | 941a7f9a |
| 70 | 20:05:19 | human_intervention.requested.v1 | 6878eb27 | efa3bcf0 |
| 71 | 20:10:44 | merge.completed.v1 | dd84f6dc | efa3bcf0 |
| 72 | 20:10:54 | human_intervention.resolved.v1 | f97aa1b2 | 6878eb27 |

Narrative of record: builder delivered in 5m50s (3 commits, service worker + manifest + PNG icons, commit `bdf22aec`, PR #15). Auditor passed in ~2 minutes with a requirement-by-requirement verification (`exp01/audit-record.json`). Merger deterministic preconditions all green — audit pass AND repository CI `pass` for the same commit read through the MP-18 workflow-runs path (`check_state: pass` in `exp01/merger-verdict.json`). The stochastic arbiter then judged the service worker cache-first update semantics production-significant and escalated exactly once (`merger-escalated-to-human`, one intervention, zero duplicates). The chain halted terminally — no retries, no re-arbitration.

Human role (played by the operator, fully bus-visible): reviewed the actual service worker diff, judged the caching blast radius trivial for a static backend-free experiment application, squash-merged PR #15 manually on GitHub (merge commit `b917e881fca4d06ef6cea11a513e8714e90efa1a`), published `merge.completed` caused by the audit pass (offset 71), then published the intervention resolution (offset 72) choosing the offered option "review the pull request and merge it manually as a human decision". The dispatcher applied the resolution (`intervention-resolution-applied`, redispatch_count 1), redispatched the audit trigger, and the re-run merger hit the already-integrated terminality gate (`merger-already-integrated-terminal`, merge_event_id dd84f6dc) — Correction B terminality proven live: no re-arbitration, no duplicate escalation, chain converged. Wall clock pitch→merged: 13m49s, of which ~5 minutes was human response time.

### exp02 — mistake counter — chain root `92ec4125-656c-4158-8155-31458c4b8d7f` — terminal state: merged (fully autonomous, zero human intervention)

| offset | time (UTC) | type | event id | caused by |
|---|---|---|---|---|
| 73 | 20:13:16 | pitch.approved.v1 | 92ec4125 | — |
| 74 | 20:17:41 | implementation.completed.v1 | 2a49a810 | 92ec4125 |
| 75 | 20:18:22 | audit.completed.v1 (pass) | c59136cb | 2a49a810 |
| 76 | 20:18:49 | merge.completed.v1 | ab110c11 | c59136cb |

Builder 4m25s, auditor 41s pass, merger preconditions green on first read (CI already green for commit `f36aaf52` when the merger checked), arbiter verdict **auto-merge** ("small and localized … no authentication, authorization, secrets, persistence, destructive data operations …"), mechanical squash merge executed through the credentialed adapter: PR #16, merge commit `d886f02541eee4a564b1f26be11ea7f11c669a8f`, merge_method squash, `check_state_at_merge_time: pass`. Wall clock pitch→merged: **5m33s, fully autonomous**.

### exp03 — pencil marks — chain root `e86f4ad3-734c-4ff6-9cdf-bc6fae43f7a4` — terminal state: merged (fully autonomous, zero human intervention)

| offset | time (UTC) | type | event id | caused by |
|---|---|---|---|---|
| 77 | 20:21:19 | pitch.approved.v1 | e86f4ad3 | — |
| 78 | 20:30:10 | implementation.completed.v1 | 5a93913e | e86f4ad3 |
| 79 | 20:31:45 | audit.completed.v1 (pass) | 248847e8 | 5a93913e |
| 80 | 20:32:13 | merge.completed.v1 | cee903f0 | 248847e8 |

Builder 8m51s (the largest increment — 290-line diff), auditor pass, merger preconditions green, arbiter verdict **auto-merge**, mechanical squash merge: PR #17, merge commit `4bc900ff9b7a91d1e6d9bac0444ed30cbd9b91fc`, `check_state_at_merge_time: pass`. Notable emergent behavior recorded in the arbiter rationale: the builder bumped the service-worker cache name `sudoku-shell-v1` → `v2` as part of touching the cached assets — the exact staleness hazard the exp01 arbiter had escalated. Wall clock pitch→merged: **10m54s, fully autonomous**.

## Machinery behavior across the window (dispatcher log, complete)

55 structured events total: 9 trigger-accepted (3 pitches + 3 implementations + 3 audits), 10 job-launching, 9 job-succeeded, 1 job-escalated-terminal, 3 audit-pass-recorded, 2 machine merge-completed, 1 merger-escalated-to-human, 1 merger-already-integrated-terminal, 1 intervention-resolution-applied. **Zero** retries, zero non-delivery failures, zero timeouts, zero dedup anomalies, zero duplicate interventions, zero correction cycles, zero CI-failure loops, zero check-recheck iterations (CI was green on first read in all three mergers), zero deadletters.

## Coherence verification (three independent witnesses agree)

1. **Bus truth**: exactly the 14 experiment events at offsets 67–80, every chain causally complete, every causation link valid.
2. **Projection truth** (`projection-final.txt`): all three chains project `merged` — exp01 with 6 events (lastEventType human_intervention.resolved; resolution correctly reveals the underlying merged state), exp02/exp03 with 4 events each. No chain stuck in `escalated`, none in `audit-passed` despite terminal merge facts — the MP-18 projection-coherence correction working as designed.
3. **Repository truth**: `galiprandi/sudoku` main tip is `4bc900ff` (exp03), preceded by `d886f025` (exp02) and `b917e881` (exp01) — three squash merges in causal order, matching the bus exactly.

## What the experiment demonstrates

- Sustained autonomous operation is real: two of three increments flowed pitch→build→audit→CI-consumption→risk-arbitration→merge with zero human involvement, in 5.5 and 11 minutes wall clock respectively.
- The human-in-the-loop path is real and convergent: escalation was exactly-once, terminal, context-rich, resolvable through the documented generic resolution path, and the resolution redispatch converged through bus-visible terminality rather than re-arbitration loops.
- Correction A is live-proven: all check consumption in this window ran through the workflow-runs API with the factory fine-grained PAT (Actions:read) — no operator-credential substitution anywhere, and the check-runs API remains correctly inaccessible (403) to the production PAT.
- Correction B is live-proven where exercised: escalation idempotence (exactly one intervention for exp01 despite the redispatch), already-merged terminality (the redispatched merger converged in 130ms without an agent run), and zero replay duplication across the operator restart.

## Honest limitations of this account

- The dedup-across-consumer-group-hop and crash-reconciliation paths were not exercised by live faults in this window; their evidence is the deterministic regression suite (454 tests), not this account. No faults were induced — the window ran clean.
- exp01's merge was performed by human hands on GitHub; the merge.completed fact for it was human-published through the CLI. That is the designed human-integration path for escalations, but it means machine-merge evidence rests on exp02/exp03 only.
- The operator restart of the dispatcher (to load the final idempotence hardening) means exp01's escalation was published by the pre-restart process; the difference is unobservable for what actually happened (single escalation, no duplicates) but is disclosed.
- All three audits passed first-time; the semantic correction loop was not exercised in this window.
