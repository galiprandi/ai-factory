# Factory economics — measured cost, speed, and quality of autonomous increments

This document presents the measured unit economics and delivery performance of the AI factory laboratory described in the [README](README.md). It is written for two audiences at once: engineers evaluating whether an event-driven autonomous factory is real, and commercial conversations about what autonomous software delivery costs and how it performs. Every number below is derived from the factory's own immutable event history and agent-consumption records, committed in this repository — the derivation chain is published alongside the results so any number can be re-derived, not merely trusted.

The factory itself is harness-agnostic: work is performed by ephemeral agents that speak an open agent wire protocol (the Agent Client Protocol, ACP). Nothing in this report depends on or discloses any specific commercial harness product — the measurement standard is the wire protocol itself, and coverage differences between harness implementations are part of the honest findings.

## Headline numbers (sustained real operation, December 2026)

Measured over the factory's sustained-operation cohort: six consecutive real chains — four product increments on a production-style application and two self-improvements of the factory machinery itself — executed end-to-end with no human participation except pitch approval and merger-escalation resolution.

| What | Measured value | Basis |
|---|---|---|
| Median lead time, pitch approval to merged | **12.4 minutes** | bus timestamps, 6/6 chains merged |
| Mean lead time, pitch to merged | 15.1 minutes | range 5.6–26.1 min |
| Merge frequency in the sustained window | 5.5 merges/day | 6 merges in a 1.08-day window (compressed experiment; see caveats) |
| Correction cycles (build–audit rework) in sustained operation | **zero** | all 6 chains passed audit on first implementation |
| Consumption per merged increment | **86–176K total tokens** (mean ≈117K) | ACP-reported per-agent usage, all roles summed |
| Cost per merged increment, reference paid pricing | **≈ US$0.007–0.011 cache-adjusted** (upper-bound mean ≈ US$0.06 without cache discount) | tokens × published per-million-token pricing; see cost section |
| Human interventions per chain | 0.33 (2 in 6 chains) | both were merger risk escalations resolved in 2.6–5.6 minutes wall-clock |

Small-sample humility applies throughout: six chains is a demonstration window, not a statistically significant population. The purpose of this report is to show that the factory *measures itself honestly*, and what the first real numbers look like.

## How the factory flows work (what is being measured)

Every increment follows the same lifecycle: a human approves a pitch; a builder agent implements it in an ephemeral container and the deterministic delivery layer opens a pull request; an auditor agent independently validates the implementation against the pitch; repository-owned CI validates mechanically; a merger agent arbitrates integration risk and either merges automatically or escalates to a human exactly once. Every fact in this lifecycle — approval, implementation, audit verdict, merge, escalation, resolution — is an immutable timestamped event on the factory's event backbone. Time and outcome measurements in this report are derived exclusively from that event history. Consumption measurements are derived from the usage data each agent reports over the wire protocol, captured per job.

## Speed — DORA-key metrics with disclosed proxies

DORA keys are industry-standard comparative vocabulary, but a laboratory factory has no production service, so each key is mapped through an explicit, conservative proxy. The proxies are designed to *understate* performance rather than inflate it; the weaknesses are disclosed, not hidden.

| DORA key | Proxy definition | Measured | Weakness disclosure |
|---|---|---|---|
| Deployment frequency | `merge` facts on the target repository main branch per calendar day in the sustained window | **5.5 merges/day** | merge ≠ production deployment; the window is a compressed experiment (1.08 days), so this measures integration throughput capacity, not a steady-state cadence |
| Lead time for changes | pitch-approved timestamp → merge timestamp | **median 12.4 min, mean 15.1 min** | measures factory flow time from human approval, not commit-to-production |
| Change failure rate | merged chains requiring any correction cycle or human intervention before integration ÷ merged chains | **2/6 = 33%** | deliberately overcounts risk: both flagged chains were *merger escalations working as designed* (the machinery deferring integration judgment to a human), not failures; zero chains required build–audit rework |
| Time to restore | first blocking event (rejection/escalation) → merge, for chains that hit one | **median 4.0 min** (n=2) | recovery of a blocked change, not restoration of a production outage; no production incident stream exists |

One honest read of the same data: every sustained-chain escalation was a deliberate governance checkpoint doing its job, and the change-failure-rate proxy counts them as friction. A factory that never escalates would score better on this proxy while being strictly less safe — which is exactly why the proxy definition matters more than the number.

## Cost per increment

### What is measured

Consumption is measured strictly through what agents report over the wire protocol per job: token usage (input/output/thought/cached) on every agent turn, and — where the harness populates it — a native cost field. The factory never estimates consumption: where an agent does not report usage, that absence is itself a reported finding rather than a number patched over with inference.

Within the committed usage extract, **every selected agent job reported token usage** — 27/27 ACP jobs in the extract, which spans the mp15–mp20 job-log eras; 20/20 in the sustained-era chains. Token-based cost accounting for the measured chains is therefore fully grounded in reported data. The extract is an explicit selection, not the retained universe: a coverage scan of all locally retained job records (committed alongside the extract as `acp-usage-coverage-scan.json`) finds 71 unique ACP job records, of which 70 carry recoverable usage and 1 does not — see the coverage limitation in *What this evidence does not show*.

### Per-increment consumption and cost, decomposed by role

Sustained cohort, per merged increment (builder + auditor + merger jobs, including failed-and-retried attempts where they occurred):

| Increment | Total tokens | Builder | Auditor | Merger | Reference cost (cache-adjusted) |
|---|---:|---:|---:|---:|---:|
| PWA shell | 86,521 | 39,377 | 27,808 | 19,336 | US$0.0076 |
| Mistake counter | 87,793 | 48,883 | 23,294 | 15,616 | US$0.0066 |
| Pencil marks | 89,411 | 44,548 | 28,550 | 16,313 | US$0.0074 |
| Factory self-improvement 01 | 109,882 | 50,110 | 37,850 | 21,922 | US$0.0082 |
| Factory self-improvement 02 | 176,084 | 100,957 | 60,597 | 14,530 | US$0.0102 |
| Elapsed solve timer (forward-measured) | 154,605 | 83,623 | 55,988 | 14,994 | US$0.0112 |

Role decomposition is stable across chains: the builder consumes roughly half of total tokens, the auditor about a third, the merger the remainder. The audit and arbitration stages together cost about as much as the build itself — autonomous quality assurance is not free, and it is honestly included in the unit cost.

### Cost conversion — disclosed pricing basis

The experiment ran on a **free pricing tier** of the agent infrastructure, so the literal invoice cost of these increments was zero — a fact we disclose rather than celebrate, because zero tells a commercial evaluator nothing. The meaningful number is consumption priced at published paid rates. Using the vendor's published paid-tier prices (US$0.5 / 1M input tokens, US$0.05 / 1M cached-input tokens, US$2.5 / 1M output tokens, captured from the harness's public model listing on 2026-12-23 and committed as evidence):

- **Cache-adjusted reference cost per merged increment: US$0.0066–0.0112** (mean ≈ US$0.0085). The cache-adjusted figure uses the published cached-input rate for the cached-read tokens agents actually reported — in these workloads most input tokens are cache reads, which is normal for iterative agents working inside one repository.
- **Conservative upper bound with no cache discount: mean ≈ US$0.06 per merged increment** (range US$0.045–0.089 over the six chains).

Even at the no-cache upper bound, the marginal consumption cost of an autonomous increment — including independent audit and risk arbitration — is on the order of **a few US cents**. The dominant cost of software change in this regime is not compute; it is the human attention consumed by escalations, measured next.

**Coverage findings, honestly stated:** the harness used in the experiment does not populate the protocol's native cost field at any pricing tier, so cost is arithmetically converted from reported tokens × published prices (a calculation over reported data, not an estimate). A second harness probed in pre-flight coverage testing populates native USD cost directly. Token usage reporting itself was uniform across all probed harnesses — the measurement is harness-agnostic in practice, and per-harness coverage variance is documented in the internal evidence.

**Correction overhead: unmeasured.** In the sustained window there were zero correction cycles, so correction cost is exactly zero for that cohort. Correction cycles did occur elsewhere in the history window — four deliberate failure-injection fixture chains each show one correction cycle in the derivation tables — but **none of those chains has usage captured in the committed extract** (their jobs predate or fall outside the captured job-log selection, and the derivation deliberately declines to reassign overlapping correction-job records without stronger evidence). Consequently the committed evidence contains no measured correction-cycle consumption at all, and this report makes no quantitative claim about it. Structurally, each correction cycle re-runs build and audit stages, so correction overhead should be expected to be substantial — but that is a hypothesis without data, stated here only so the gap is visible. Deliberate fixture chains are excluded from product-operation aggregates but retained in the committed derivation tables.

## Human cost — the scarce input

The human is part of the unit economics. In the sustained cohort:

- **Interventions: 2 in 6 chains** — both were merger risk arbitrations escalating integration to the human (one product increment touching sensitive surface area, one factory self-modification arbitrated as infrastructure-significant).
- **Human resolution latency: 2.6 and 5.6 minutes wall-clock** — measured as escalation-fact to resolution-fact on the bus. This is an upper bound on active human effort (it measures availability, not continuous attention).
- **Integration authority:** 4 of 6 chains merged fully autonomously; 2 required human integration after escalation. Human involvement is therefore **bounded, interrupt-driven, and minutes-scale** — the default state of the factory is autonomous flow, and human attention is a priced exception rather than an operating input.
- The human role that never disappears: **pitch approval**. Every chain begins with a human deciding what should be built. The factory economics measure the cost of execution, not the cost of product judgment.

Across the entire history window including machinery-construction eras — all 23 chains in the committed bus window — 12 escalation events occurred, concentrated in 8 chains — most of them deliberate negative-test fixtures or early-machinery environment failures. The honest read: mature sustained operation converges toward rare, fast, governance-driven human touches; immature machinery fails toward escalation, which is the correct failure direction.

## Quality and outcomes

- **Outcome distribution, full window (23 chains, nothing omitted):** 10 merged, 7 pre-merger-era audit passes (machinery construction era, before the merger existed), 5 escalated-unresolved (all deliberate negative fixtures or construction-era environment failures), 1 incomplete manual walkthrough. Fixture chains were designed to fail — their outcomes are the machinery correctly rejecting bad work, and they are labeled as fixtures in the derivation tables rather than silently mixed into product-operation aggregates.
- **Sustained operation: 6/6 merged, 6/6 first-pass audit success, zero correction cycles.** The first-pass success rate reflects small, well-shaped pitches as much as builder capability — pitch shaping is part of the factory's operating discipline, and the sample is small.

## What this evidence does not show

- No production service exists, so nothing here speaks to operational reliability, incident economics, or deployment in the strict DORA sense.
- Six sustained chains is a small sample measured over two days; the numbers demonstrate measurability and first-order magnitude, not statistical stability.
- Consumption coverage is bounded by the extract, and the extract is a selection. The committed usage extract covers 27 jobs, all with reported usage — but the coverage scan of all locally retained job records (`.factory/evidence/mp20/raw/acp-usage-coverage-scan.json`, deduplicated by job id, per-copy content hashes pinned) finds **71 unique ACP job records: 70 with recoverable usage, 1 without**. The counterexample is a builder job (`2f9af003…attempt-2`, committed in the scan with source hash) that was SIGKILLed (exit 137) mid-session before its final response: 175 protocol exchanges were recorded, but no final `PromptResponse.usage` exists — only 8 partial mid-session usage-update notifications survive. **This is a real measurement blind spot with direct economic meaning: consumption of jobs that die before their final response is unmeasured or only partially measured.** It is exactly the failure mode quantified in the retry-waste finding below — in the forward-measured chain the same kind of kill happened *after* the agent sessions had completed, so usage happened to survive in host-local records; had the kills landed mid-session, that consumption would have been invisible to protocol-level capture. Cost-per-increment figures in this report are therefore grounded-but-incomplete wherever jobs die mid-flight; nothing in the machinery estimates around the gap.
- Wall-clock lead times include human escalation latency where escalations occurred; autonomous segments are faster than end-to-end numbers imply.
- Retry waste, measured live: in the forward-measured chain, the build and audit jobs each suffered a container kill (SIGKILL) *after* their agent sessions had completed successfully, forcing full retries. Of that chain's 154,605 total tokens, ≈71,000 (46%) were consumed by the killed first attempts — real measured cost of fragile container lifecycle, honestly included in the per-increment totals. The retry mechanism itself worked as designed; the waste is a machinery finding, not hidden.

## Reproduce every number

The complete derivation chain is committed in this repository:

1. **Raw bus extract**: `.factory/evidence/mp20/raw/bus-window.jsonl` — 95 events, offsets 0–94, every chain in the window included by construction; SHA-256 pinned in `bus-window-manifest.json`.
2. **Raw consumption extract**: `.factory/evidence/mp20/raw/acp-usage-job-summary.json` + `acp-usage-raw.jsonl` — per-job usage exactly as reported over the wire protocol, with source SHA-256 per originating job record; agent reasoning, prompts, and tool content are deliberately excluded from the public extract.
2a. **Coverage scan**: `.factory/evidence/mp20/raw/acp-usage-coverage-scan.json` — regenerated by `scripts/economics/scan_usage_coverage.py`; coverage facts over the full locally retained job-record universe (71 unique jobs), deduplicated by job id with per-copy source SHA-256, no behavioral content copied.
3. **Pricing document**: `.factory/evidence/mp20/raw/pricing.json` — the disclosed rate source used for cost conversion.
4. **Analysis**: `scripts/economics/analyze_factory_economics.py` regenerates `.factory/evidence/mp20/derived/economics-analysis.json` and the full derivation tables (`economics-derived-tables.md`) — including per-chain event-level detail, fixture labeling, cohort aggregates, and every proxy definition.
5. **Forward instrumentation**: the runtime capture addition (`ai_factory_runtime/usage.py`, diff-visible in the MP-20 commits) is the minimal machinery that preserves protocol-reported usage as factory evidence for every future chain.

If any number in this document cannot be re-derived from those artifacts, that is a defect — report it as one.
