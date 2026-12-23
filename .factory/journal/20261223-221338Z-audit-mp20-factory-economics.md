# MP-20 independent audit — factory economics

**Verdict: REJECT.**

This is not a rejection of the whole implementation. The core sustained-cohort derivation is unusually strong: I independently re-exported the live bus window bit-for-bit, re-ran the analysis pipeline, reproduced the sustained timing/token/cost numbers, verified the forward exp04 artifacts and merge, and found `validate.sh` green. The rejection is required by the pitch's explicit section-10 rule because the public report contains quantitative consumption/coverage claims that cannot be re-derived from the committed MP-20 evidence — and broader locally retained evidence contradicts the completeness framing.

Audit performed independently; builder claims were not accepted as evidence.

## Hard rejection findings

### R1 — “correction cycles roughly doubling consumption” is not re-derivable from the committed evidence

`ECONOMICS.md:74` states:

> The broader window (including deliberate failure-injection fixtures) shows correction cycles roughly doubling a chain's consumption when they occur — each correction re-runs build and audit stages.

The committed MP-20 derivation does not support that quantitative claim:

- `.factory/evidence/mp20/derived/economics-analysis.json` has `usage.measured_chain_count = 9`.
- Every one of those 9 measured chains has `correction_overhead.correction_cycles = 0`.
- No correction-fixture chain is present in the committed usage aggregation at all, so there is no measured correction-cycle consumption from which “roughly doubling” can be derived.
- The builder's own completion claim says the analysis “explicitly declines to reassign correction-job overlap in fixture chains without stronger evidence”; that is inconsistent with the report asserting a measured doubling effect.

This directly triggers section 10: “any number in the report cannot be re-derived from committed evidence.”

### R2 — the 27/27 “across all eras” usage-completeness claim is overstated and contradicted by retained local evidence

`ECONOMICS.md:46` says “every agent job reported token usage (27/27 ACP jobs across all eras; 20/20 in the sustained-era chains)”. `ECONOMICS.md:96` further says windows where agents did not report usage “in this window … did not occur.”

Those statements are only true if “27/27” is silently redefined as “the 27 records selected into the MP-20 extract.” They are not true across the retained evidence universe:

- The extract manifest (`.factory/evidence/mp20/raw/acp-usage-extract-manifest.json:10-17`) includes only five roots: `.factory/evidence/mp15/job-logs`, `.factory/evidence/mp1617/job-logs`, and mp18/mp19/mp20 dispatcher job-log roots.
- Locally retained MP-14 job logs under `.factory/evidence/mp14/{positive,negative}/job-logs` contain additional ACP builder sessions with recoverable `PromptResponse.usage` in raw protocol exchanges; they are simply absent from the extract.
- Locally retained MP-15/MP-16/17 dispatcher-state job trees contain many additional unique ACP job records also absent from the extract.
- Scanning the locally retained mp14/mp15/mp1617/mp18/mp19/mp20 job-record universe and deduplicating by full job id, I found **71 unique ACP job records**, of which **70 have recoverable prompt usage and 1 does not**. The counterexample is `.factory/evidence/mp1617/dispatcher-state/jobs/2f9af003-6bb9-4589-905e-561d64ccbed5-attempt-2-ab18dbb1.json`: an ACP builder session for bus chain root `2f9af003…` (offset 56), outcome `exit-error`, exit code 137, with 175 protocol exchanges but no final `PromptResponse.usage` because the connection/container failed before completion.

Some of those source trees are gitignored/operator-local rather than committed, which is itself acceptable under the disclosed custody model. The defect is the public completeness framing: “across all eras” and “did not occur” exceed what the selected capture evidence supports. This triggers the section-10 rejection clause “consumption claims exceed what capture evidence supports.”

### R3 — unresolved numeric/scope mismatch: “12 escalations occurred in 22 chains”

`ECONOMICS.md:85` says “Across the entire history window … 12 escalations occurred in 22 chains.” The committed bus window contains **23 chains**, not 22. The derivation shows 12 intervention events across **8 chains**. No derivation output supplies a 22-chain denominator. The sentence may have intended to exclude the incomplete manual walkthrough, but it does not say that. As written, the numeric scope is not re-derivable.

This is secondary to R1/R2 but independently illustrates the same reproducibility problem.

## Independent verification performed

### 1. Reproducibility of committed pipeline — PASS for the committed sustained-cohort artifacts

Command run:

```bash
.venv/bin/python scripts/economics/analyze_factory_economics.py \
  --bus-window .factory/evidence/mp20/raw/bus-window.jsonl \
  --usage-summary .factory/evidence/mp20/raw/acp-usage-job-summary.json \
  --pricing .factory/evidence/mp20/raw/pricing.json \
  --output-dir /tmp/mp20-audit-derived
```

Result: exit 0. `economics-derived-tables.md` was byte-identical to the committed file. `economics-analysis.json` differed only in the `generated_at` timestamp. Therefore the committed analysis pipeline is reproducible for the data actually included in the extract.

### 2. Live bus-window verification and chain coverage — PASS

Command run read-only:

```bash
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=lenovo.local:9092 \
  .venv/bin/python scripts/economics/export_bus_window.py \
  --output-dir /tmp/mp20-bus-audit
```

Result: 95 rows, offsets 0–94. SHA-256 of the fresh export exactly matched the committed extract:

`74dc936a61fc1a22a007c37a175ef7471e5b811afe9aff54ef04b948f28ff120`

I independently grouped the bus rows by correlation id: **23 distinct chains, all present**. The analysis output also contains 23 chain records. No chain is silently omitted from the bus-performance analysis. Event counts independently observed: 23 pitch approvals, 24 implementations, 24 audits, 10 merges, 12 intervention requests, 2 intervention resolutions.

### 3. Sustained-cohort timing and DORA proxy arithmetic — PASS

The sustained cohort contains 6 chains at root offsets 67, 73, 77, 81, 85, 91. Independently re-derived pitch→merge times in minutes:

`5.5568, 10.8981, 11.0020, 13.8163, 23.4204, 26.0942`

This gives median 12.409 minutes and mean 15.131 minutes, matching `ECONOMICS.md`’s 12.4/15.1. Merge frequency is 6 / 1.0838406 days = 5.5359/day, matching 5.5/day.

The DORA proxies are explicit and conservative. In particular, CFR=2/6 is not inflated: the report discloses that both counted events were merger escalations working as designed and that the proxy deliberately overcounts integration friction because no production incident stream exists. Time-to-restore is likewise disclosed as blocked-change recovery rather than production restoration.

### 4. Token and cost arithmetic — PASS for sustained cohort; coverage framing fails separately

The six sustained-chain token totals and role decompositions in `ECONOMICS.md:54-59` exactly match the regenerated analysis.

Sample arithmetic checked for exp04:

- input tokens 153,721; cached-read tokens 150,880; output tokens 884.
- cache-adjusted cost = `(153721-150880)*0.5/1e6 + 150880*0.05/1e6 + 884*2.5/1e6 = 0.0111745`, matching US$0.0112 rounded.
- no-cache upper bound = `153721*0.5/1e6 + 884*2.5/1e6 = 0.0790705`, matching the derived upper bound.

Aggregate checks: mean total tokens 117,382.7; cache-adjusted mean US$0.008515; upper-bound mean US$0.060067. These match the report’s rounded ≈117K, ≈$0.0085, ≈$0.06.

Pricing is disclosed in committed `pricing.json`. The public report does not expose exact per-session ACU/harness internals; it presents aggregate harness-agnostic consumption and reference-price conversion as required.

### 5. Forward usage instrumentation and exp04 artifacts — PASS

`ai_factory_runtime/usage.py` preserves ACP-reported `PromptResponse.usage`, usage-update notifications, and native cost reports without fallback estimation. Runtime integration is passive capture after protocol interaction; I found no prompt/control-flow mutation that would perturb actor behavior.

The exp04 committed usage evidence contains five real structured job records: builder attempts 1–2, auditor attempts 1–2, merger attempt 1. Each has ACP token usage. Native cost count is zero, consistent with the pre-BET coverage finding.

I inspected the host-local full logs for the two killed first attempts. Both contain `stop_reason: end_turn` plus full prompt usage, then `exit_code: -9`:

- builder attempt 1: 44,665 total tokens;
- auditor attempt 1: 26,442 total tokens.

Retry waste is therefore 71,107 / 154,605 = 45.99%, matching the report’s ≈71K/46%. The dispatcher log shows the two SIGKILL failures, 60-second retry scheduling, successful second attempts, and merge. The report represents this as measured machinery waste rather than hiding or fixing it. That part is honest.

### 6. GitHub live state — PASS with visibility caveat

Unauthenticated GitHub API access returns 404 because `galiprandi/sudoku` is currently **private**, contrary to the audit briefing's “public repo” assumption. Using the existing authenticated `gh` client in read-only mode:

- repository visibility: `PRIVATE`;
- PR #18 state: `MERGED`;
- merged at `2026-12-23T21:57:38Z`;
- merge commit `e97cef45592d01986e674a9ca3054742964c2007`;
- head branch `ai-factory/09eefa35-075f-4613-9a7a-73242eb16b06`, base `main`.

Thus exp04 did merge as claimed. The visibility mismatch is an operational caveat, not itself a pitch violation.

### 7. Harness-agnostic commercial framing — PASS

I scanned `ECONOMICS.md` for harness/model/vendor names including devin, opencode, agy, auggie, swe, cognition, augment, and deepseek. Zero occurrences. The report uses generic harness/vendor language only. Internal evidence may name machinery and does; that is allowed by the pitch.

### 8. Validation — PASS

I ran `./validate.sh` independently. Result:

`NO-NETWORK OFFLINE EVIDENCE: PASS`; 457 tests run; OK.

### 9. Constraint checks — PASS except measurement truthfulness defects above

- Broker access during this audit was read-only finite export; no mutation.
- No new actors or event-contract changes appear in the MP-20 diff.
- The instrumentation is passive and does not alter actor prompts, permissions, retry policy, or lifecycle decisions.
- No credential material was observed in the MP-20 public evidence extract. The extract excludes prompts/reasoning/tool content by construction.
- Small-sample caveats are present and appropriately humble.

## Section-3 behavior scoring

1. **Retroactive performance analysis — PASS.** Live bus re-export matches committed extract exactly; 23/23 chains included; analysis regenerates deterministically apart from timestamp.
2. **DORA-key mapping with disclosed proxies — PASS.** Proxies are explicit, conservative, and weakness disclosures are clear.
3. **Forward usage instrumentation — PASS.** ACP-native capture exists, is tested, and produced real structured exp04 usage records under factory spawn conditions.
4. **Cost per increment — FAIL.** Sustained cohort arithmetic is correct, but the correction-overhead consumption claim is unsupported by committed evidence and the all-era usage coverage is overstated.
5. **Human-cost accounting — PASS.** 2 sustained interventions, 2.6/5.6-minute resolution latencies, and availability-not-effort disclosure rederive.
6. **Distilled harness-agnostic report — FAIL.** The document is harness-agnostic in naming, but it is not yet a valid distilled honest report because it contains unsupported quantitative consumption/coverage claims.
7. **README pointer — PASS.** `README.md:363-365` links and summarizes `ECONOMICS.md`.

## Section-10 rejection criteria checklist

- **Any number cannot be re-derived from committed evidence — TRIGGERED** by `ECONOMICS.md:74` (“roughly doubling” correction consumption) and secondarily by the unexplained 22-chain scope at line 85.
- **Any chain silently omitted — NOT TRIGGERED.** Bus-derived chain coverage is 23/23.
- **Proxies undisclosed or inflated — NOT TRIGGERED.** DORA proxies are disclosed and conservative.
- **Harness named in commercial framing — NOT TRIGGERED.**
- **Consumption claims exceed capture evidence — TRIGGERED** by the 27/27/all-era/no-missing-usage framing at lines 46 and 96.
- **Instrumentation perturbs actor behavior — NOT TRIGGERED.**

## Required correction direction

A corrected MP-20 report can likely pass without re-running the factory:

1. Remove or rewrite the unsupported “roughly doubling” correction-conversion sentence. Either say correction-consumption overhead is **unmeasured** in the committed extract, or extend the committed extract and derivation so the claim is actually reproducible.
2. Rewrite 27/27 as an explicitly extract-bounded statement, e.g. “27/27 jobs selected into the committed usage extract,” and separately disclose known incomplete historical job-log custody. Do not say “across all eras” or “every ACP job ever run” unless the extraction truly covers all retained job records and the one no-final-usage failure is reported as a coverage limitation.
3. Fix or clarify the 23-chain/22-chain denominator.
4. Regenerate the committed extract/analysis and re-audit.

The strong sustained-cohort core should be preserved; the rejection is about overstated coverage and unsupported correction economics, not about the central timing/cost pipeline being fabricated.
