# Pitch: MP-20 — factory economics: cost, speed, and quality measured

## 1. Validated final objective

The factory's unit economics and delivery performance are measured honestly and published as a distilled, harness-agnostic report in the public repository: what an increment costs (ACU, wall-clock, human interventions), how fast it flows (DORA-key-aligned metrics), and at what quality — derived empirically from bus history and instrumented forward measurement, with every proxy definition disclosed.

## 2. Problem and evidence

The experiment proved autonomy (MP-18) and self-modification (MP-19) but never measured what operation costs or how it performs in industry-comparable terms. The user requires this data for dual use: internal engineering truth and external commercial material. The bus contains complete timestamped causal history for 5+ real chains; Devin CLI sessions report server-side ACU/credit/token consumption via `/usage` and `/session-stats`. Round decisions journalized 2026-12-23.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Retroactive performance analysis**: a reproducible derivation from the raw event bus of per-chain and aggregate metrics for all completed real chains (sudoku MP-15/16/18 series, factory MP-19 series): lead time per stage and end-to-end, merge frequency, correction cycles, escalation counts and resolution times, outcomes distribution. No cherry-picking: every chain in the bus window counted.
2. **DORA-key mapping with disclosed proxies**: deployment frequency, lead time for changes, change failure rate, time to restore — each with an explicit, conservative proxy definition documented next to the number. Where a proxy is weak (e.g. no production exists), the report says so rather than inflating.
3. **Forward usage instrumentation, ACP-native**: the ACP wire protocol already standardizes harness-agnostic usage reporting — `PromptResponse.usage` (total/input/output/thought/cached tokens) and `UsageUpdate` (including a native `cost` field) exist in the SDK the factory already uses, but the runtime currently discards everything except `stop_reason`. The minimal machinery addition: capture usage data from the ACP session per job and preserve it as factory evidence — ideally as bus-visible facts or job-linked artifacts. Pre-BET spike resolved the central unknown for two harnesses (journalized 2026-12-23): devin cli populates usage tokens but not cost; opencode populates both including native USD cost. Residual empirical work: verify population in-container under factory spawn conditions, and capture mechanics. **User decision: no fallback estimation — measurement is defined as what ACP reports. If the harness does not populate usage data, that absence is itself the reported finding: a harness coverage limitation, stated as such, with zero substitution by server-stats scraping, token estimation, or any other proxy.** Cost conversion where token data exists: tokens x model pricing with the pricing source disclosed, or the native cost field when populated; where neither exists, cost is honestly unmeasured for that harness.
4. **Cost per increment**: combining retroactive timing with captured consumption: cost per merged increment decomposed by actor role (build/audit/arbitrate) and by correction overhead — for whichever window consumption data actually covers, honestly bounded.
5. **Human-cost accounting**: human interventions per chain and approximate resolution effort — the human is part of the unit economics.
6. **The distilled report**: a public-repo document presenting the factory's measured economics harness-agnostically (no harness/agent naming in commercial framing), suitable for both engineering evaluation and commercial conversation. Raw methods and data derivations published alongside for credibility.
7. README updated with a pointer to the economics report.

## 4. High-level conceptual solution

Measure what already happened before building new measurement. The bus is the system of record for time and outcomes; harness session stats are the system of record for consumption. The report is a compression artifact over both.

## 5. Included scope

- Bus analysis tooling/scripts (operator-level or factory-level, builder's choice with justification).
- Forward usage-capture instrumentation (minimal, runtime-adjacent).
- Retroactive measurement of all existing chains; forward measurement of any chains that run during the MP.
- The distilled public report with disclosed methodology.

## 6. No-gos

- No harness/agent naming in the commercial-framing report — internal evidence may name machinery, public economics framing may not.
- No inflated or cherry-picked numbers — every chain in window counted, every proxy disclosed.
- No new actors, no changes to event contracts unless strictly required for usage capture (and then minimal).
- No fabricated precision — where consumption data is missing (historical chains, or harnesses not populating ACP usage), the report says so and states the coverage limitation instead of estimating silently. No fallback estimators of any kind.
- No optimization work — this MP measures, it does not improve the numbers.

## 7. Critical constraints

- Analysis must be reproducible: scripts + raw data extracts committed as evidence so numbers can be re-derived.
- Sensitive cost figures (the user's actual credit spend) are publishable per user decision — but exact per-session ACU linked to harness internals stays in internal evidence; the public report presents harness-agnostic cost-per-increment units.
- The instrumentation must not perturb the measured system (measurement overhead negligible, no behavior change in actors).

## 8. Builder freedoms

- Where analysis tooling lives; capture mechanics for usage; report format and information design.
- Whether forward measurement runs on new sudoku increments or synthetic chains — but real work preferred.
- Exact metric formulas within disclosed-proxy discipline.

## 9. Rabbit holes and unknowns

- The harness may not populate ACP usage fields — per user decision that is reported as harness coverage limitation, never patched over with estimates.
- Historical chains predate usage capture: consumption retrodata may be partially or fully unavailable — the report bounds rather than invents.
- DORA mapping is genuinely contestable (merge ≠ deploy, no production incidents exist) — the defense is disclosure, not assertion.
- Small sample sizes (5-8 chains): statistics must be humble.

## 10. Rejection criteria

Audit rejects if: any number in the report cannot be re-derived from committed evidence; any chain in the measurement window is silently omitted; proxies are undisclosed or inflated; the harness is named in commercial framing; consumption claims exceed what capture evidence supports; measurement instrumentation perturbs actor behavior.
