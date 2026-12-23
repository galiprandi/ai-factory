# MP-20 builder completion claim — factory economics (power-loss continuation)

**Implementation claim, not acceptance evidence.** This is the report of the Builder who continued MP-20 after the power-loss event killed the predecessor mid-construction. Independent audit is required before acceptance.

## Recovery narrative (input for the resilience round)

### What survived the power loss

The predecessor's checkpoint commit `6d1e703` preserved ~10 minutes of uncommitted work exactly: `ai_factory_runtime/usage.py` (148 lines, complete and coherent), the runtime integration diff (8 lines, correct), `tests/test_usage.py` (3 tests, all passing on first run under the project venv), the three `scripts/economics/` tools (export/extract/analyze, ~960 lines), and the exp04 pitch draft. **Everything essential was recoverable; nothing material had to be rewritten.** The work was far more complete than "mid-construction" suggested — the tooling was essentially finished and needed validation, not repair.

### What was inconsistent or needed verification

1. The analysis script hard-codes `MP20_FORWARD_ROOT_OFFSET = 91` and a chain-classification table keyed by bus offsets — correct for the window as exported, but brittle by construction; documented, not fixed (measurement tooling, not machinery).
2. The checkpoint state had never been executed end-to-end. Validation findings on first execution: all three tools ran clean against the real bus; the only adjustment needed was extending the extraction roots (see below).
3. `MP20_FORWARD_ROOT_OFFSET = 91` proved exactly right: the forward chain root event landed at offset 91 as the checkpoint anticipated.

### What was redone or extended beyond the checkpoint

1. **Extraction coverage extended**: the predecessor's design extracted only mp18/mp19 job logs; mp15/mp1617 evidence job-logs exist on the host and were added, extending consumption measurement from 15 to 27 ACP jobs and from 5 to 9 measured chains.
2. **Pricing document authored** (`pricing.json`) — the predecessor had no committed pricing artifact; rates captured from the public `devin models` listing.
3. **Forward chain executed** (exp04) — the predecessor had only drafted the pitch.
4. **ECONOMICS.md, README pointer, this claim** — the deliverable documents.

### Recovery cost

Total continuation time was dominated by *executing* the measurement (the forward chain takes ~23 minutes wall-clock by design), not by reconstructing predecessor work. The checkpoint discipline rule is validated by direct experience: reconstruction cost was near zero because the state was committed. Had the host filesystem not survived, the same checkpoint in git would still have preserved everything except the empirical validation runs, which are reproducible by construction.

## Pitch behavior coverage (section 3, the seven observable behaviors)

1. **Retroactive reproducible bus analysis** — done. `scripts/economics/export_bus_window.py` exported the finite bus window (95 events, offsets 0–94, SHA-256 pinned manifest); `analyze_factory_economics.py` derives per-chain and aggregate metrics for **all 23 chains in the window, zero omitted** — lead times per stage, merge frequency, correction cycles, escalation counts and resolution times, outcome distribution. Scripts + raw extracts committed under `.factory/evidence/mp20/raw` and `derived/`. Chain classification labels fixtures explicitly so fixture evidence is never silently mixed into product-operation aggregates.
2. **DORA-key mapping with disclosed proxies** — done. All four keys mapped with conservative proxy definitions embedded in the analysis output and restated in the report, each with weakness disclosure (no production exists; compressed experiment window; proxy deliberately overcounts risk).
3. **Forward ACP usage capture** — done and empirically validated in-container. `ai_factory_runtime/usage.py` + runtime integration capture `PromptResponse.usage`, all `UsageUpdate` notifications, and native cost reports into every job record. In the exp04 forward chain all 5 ACP jobs (including the two killed-and-retried attempts) produced structured usage accounting. Residual unknown from the pitch resolved: usage IS populated in-container under factory spawn conditions; cost remains unpopulated (consistent with the pre-BET spike). No-fallback discipline held throughout: nothing estimated anywhere in the pipeline. Divergence discipline: the instrumentation is host-side runtime code; the mp20 dispatcher was started fresh with the new code at an operator start point — no in-place mutation of running machinery, no actor image changes.
4. **Cost per increment by role + correction overhead** — done. Per-chain consumption decomposed builder/auditor/merger with cache-adjusted and upper-bound reference pricing, honestly bounded: sustained cohort fully measured; correction overhead exactly zero in the sustained cohort (zero correction cycles occurred); the analysis explicitly declines to reassign correction-job overlap in fixture chains without stronger evidence.
5. **Human-cost accounting** — done. Interventions per chain, resolution elapsed (2.6–5.6 min for the two sustained-cohort merger escalations), manual integrations counted; proxy definition discloses that resolution elapsed is availability, not continuous effort.
6. **Distilled public harness-agnostic report** — done. `ECONOMICS.md` at repo root: zero harness/agent naming (verified by scan), methods and raw derivation chain published alongside, every number traceable to committed artifacts.
7. **README pointer** — done (MP-20 section added).

## Key numbers (sustained-real cohort, 6 chains)

- Lead time pitch→merge: median 12.4 min, mean 15.1, range 5.6–26.1; 6/6 merged, 6/6 first-pass audit, zero correction cycles.
- Merge frequency proxy: 5.5/day over the compressed 1.08-day window.
- Change-failure-rate proxy: 2/6 (both merger escalations working as designed).
- Time-to-restore proxy: median 4.0 min (n=2).
- Consumption per merged increment: 86–176K tokens (mean ≈117K); reference paid-tier cost US$0.0066–0.0112 cache-adjusted (mean ≈$0.0085); no-cache upper bound mean ≈$0.06.
- 27/27 ACP jobs across all eras measured with prompt_response_usage; zero native cost reports (harness coverage finding, exactly as spiked pre-BET).

## Deviations and honest findings

1. **Retry waste measured live**: in exp04, the builder attempt 1 AND auditor attempt 1 both completed their ACP sessions (stop_reason end_turn, full usage captured) and then their containers died SIGKILL (-9) during/after session teardown. The runtime treats this as failure and retries — correct conservative behavior — but ≈71K of exp04's 154.6K tokens (46%) are wasted retry consumption. This pattern did NOT occur in mp18/mp19 on the pre-power-loss host. Whether this is a post-reboot host-environment artifact or a machinery regression is undiagnosed — flagged as resilience-round input. MP-20 measured it rather than fixing it (no optimization in scope).
2. **Retroactive usage recovery exceeded expectations**: the pitch rabbit hole warned historical consumption might be unavailable; in fact raw protocol exchanges in old job logs preserved PromptResponse.usage for every ACP job ever run, making retroactive measurement complete rather than partial.
3. **Job-log custody practice**: full ACP job logs remain operator-local (gitignored dispatcher-state), matching mp15/mp1617/mp18/mp19 practice; the committed `acp-usage-raw.jsonl` carries the actual usage facts plus per-source SHA-256, so every consumption number re-derives from committed evidence alone, but the richest raw stream is host-local. Disclosed, not changed.
4. **exp04 pitch assessment**: sound as drafted — small, mechanically validatable, consistent with exp01-03 shaping; used unmodified. Chain merged autonomously with zero human intervention (PR #18 on galiprandi/sudoku).
5. Checkpoint discipline followed: 4 WIP checkpoints committed and pushed during continuation (validated tooling, extended extraction, report draft, final).

## Constraints compliance

- PAT never left the adapter boundary; no credentials in any evidence (runtime redaction active; usage extract excludes reasoning/prompts/tool content by construction).
- Redpanda used read-only tail exactly as mp18/19; never mutated; no unrelated topics touched.
- Small-sample humility stated in the report; every proxy disclosed; no chain omitted; no cherry-picking (23/23 chains in window in derivation tables).
- validate.sh green after all changes (457 tests).

## Evidence locations

- Raw: `.factory/evidence/mp20/raw/` (bus-window.jsonl + manifest, acp-usage-raw.jsonl, acp-usage-job-summary.json + manifest, pricing.json)
- Derived: `.factory/evidence/mp20/derived/` (economics-analysis.json, economics-derived-tables.md)
- Forward chain: `.factory/evidence/mp20/exp04/` (ingest/delivery/audit/merger artifacts), `exp04-dispatcher.log`
- Report: `ECONOMICS.md`; tooling: `scripts/economics/`; instrumentation: `ai_factory_runtime/usage.py`, `runtime.py` diff; tests: `tests/test_usage.py`
