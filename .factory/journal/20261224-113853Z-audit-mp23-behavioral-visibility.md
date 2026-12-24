# AUDIT: MP-23 behavioral visibility — verdict PASS

Independent audit of builder claim `20261224-113313Z-claim-mp23-behavioral-visibility.md`
against pitch `.factory/pitches/mp23-behavioral-visibility.pitch.md`. All findings empirically
verified by the auditor; no builder claim taken at face value.

## Verdict: PASS — with mandatory-correction findings (non-blocking, documented below)

No rejection criterion fires. Two factual inaccuracies in the interpretive prose and one
coverage-metric weakness were found in exactly the shadow-experiment area; they are documented
below and should be corrected, but they do not constitute fabrication, post-rationalization,
or smoothing-over: the machine artifacts are correct and the substantive mechanisms were
independently verified.

## Empirical verification performed

### 1. Determinism — VERIFIED (critical check)

Re-ran `python3 scripts/distill_behavior.py` twice into fresh directories with the repo venv:
- run1 vs run2: byte-identical for all four artifacts.
- run1 vs committed corpus: byte-identical for all four artifacts (`behavioral-facts.jsonl`,
  `behavioral-chains.json`, `behavioral-surface.md`, `distillation-manifest.json`).
No hidden timestamps. Input-embedded unix timestamps are data, not generation nondeterminism.
`shadow_experiment.py` re-run also reproduces `shadow-experiment.json` byte-identically.

### 2. Schema traceability — VERIFIED with minor blemish

Every core measurement field traces to a DQ in `DECISION_QUESTIONS`, which is machine-embedded
in every fact (not just documentation). Minor blemish: `thinking.plan_entry_count` is not
listed under any DQ — a small data-availability orphan field. Identity/linkage metadata
(job_id, timestamps, source hashes) is defensible reproducibility plumbing, not schema bloat.
Not rejection-grade: the schema is overwhelmingly decision-question driven.

### 3. Human surface single-source — VERIFIED (strongest form)

Only one writer of `behavioral-surface.md` exists (`scripts/distill_behavior.py` line 279),
fed exclusively by the aggregated machine facts in the same pipeline run. Byte-identical
regeneration proves the committed surface is exactly generator output — divergence by
hand-edit is impossible without breaking reproducibility, which is now continuously checkable.

### 4. No thought-stream leakage / secrets — VERIFIED

Independent scan of all committed mp23 artifacts: longest factual string is 117 chars
(a source path, matching the claim); longer strings are only the shadow signal-definition
prose. No thought-like phrasing ("I will", "let me", …) anywhere. Secret-pattern scan
(ghp_, sk-, github_pat_, private keys, token/password assignments): zero hits. Surface
contains only counts, kinds, verbs, booleans.

### 5. Shadow experiment — VERIFIED, with findings (dig-hardest area)

**(a) Pre-declaration evidence.** Git history: signal definitions committed in `1da1c17`
(11:27Z) BEFORE the output artifacts in `c7e2c0f` (11:32Z); the script was never modified
afterward, and its output reproduces byte-identically. No evidence of post-hoc signal
alteration. The era-confounding/dialect analysis is post-computation interpretation, but
the builder discloses exactly this (claim deviation 4) and the original computation stands
unaltered. Within-session local iteration cannot be excluded by git evidence, but nothing
suggests it. ACCEPTED as honest.

**(b) SQ1 positive-null — sample-verified.** 3 random auditor jobs independently re-derived
from raw operator-local records: all three show genuine diff reads (sed/cat of diff.patch)
and validation-like executions. Booleans are grounded in the raw stream, not fabricated.
20/20 agreement figure confirmed in the json. Caveat (disclosed by builder): detection is
loose — `node --check` syntax checks count as validation, and the agreement metric is
semi-vacuous for the 2 non-pass verdicts (`supported or verdict != pass`). The positive
finding (verification behavior is uniform) is real but partly a measurement artifact of
loose detection. Reported honestly as such.

**(c) SQ2 informative failure — mechanism independently verified, prose has a factual error.**
- pi_acp builder: confirmed NO rawInput on any of 9 tool calls; coverage flag correctly false.
- opencode builder: rawInput IS present but hollow — `{}` for read/edit/search, `{"cwd": …}`
  only for execute calls. No commands, no paths. Signatures genuinely collapse (distinct 4 of
  17, max_run 6). The false-positive mechanism claimed in the analysis is REAL and verified.
- TRUE POSITIVE confirmed: devin chain d4ef2aab anomalous + troubled.
- **FINDING F1 (factual error in prose):** SHADOW-EXPERIMENT.md and SCHEMA.md state
  "`tool_target_detail_observed: false` for both harnesses". This is false for opencode —
  the committed corpus itself records the flag as `true` for opencode (manifest agrees: true).
  The substantive mechanism (no usable target detail) is correct, but the parenthetical
  misreports their own machine facts. Documentation inaccuracy, not fabrication.
- **FINDING F2 (coverage metric weakness):** `tool_target_detail_observed` measures rawInput
  presence/non-emptiness, not target usefulness. opencode's cwd-only rawInput counts as
  "target detail observed" — the metric over-reports for hollow-rawInput dialects. Borderline
  against the no-fabricated-completeness no-go; mitigated because the analysis itself
  correctly treated opencode as targetless. Should be tightened (e.g. require command/path
  keys) in a correction round.
- Era count trivial discrepancy: report says 24/36 chains pre-merger-era; auditor measures 23
  under either counting method. Immaterial to the confounding argument.

**(d) SQ3 null result — honestly represented.** Numbers reproduce (18/20 self-validated,
rates 0.889 vs 1.0); the report explicitly refuses to conclude and flags detector looseness
as a possible artifact. Null-as-valid-finding per pitch section 9.

### 6. Coverage honesty — VERIFIED

Per-root job counts in manifest match reality; mp21-corrections contains only fixture jobs
(33333333-/22222222- synthetic UUIDs) as claimed; linkage basis disclosed per job
(32 builder-trigger, 39 sidecar, 24 fallback); 25/36 partial chains disclosed, no smoothing.
95 jobs / 36 chains plausible against multi-attempt, multi-role chain structure.

### 7. Regression — VERIFIED independently

`./validate.sh` run by auditor: 485 tests OK, no-network offline suite PASS. MP-20 economics
spot-check: sha256 of committed `acp-usage-raw.jsonl` and `acp-usage-job-summary.json` match
`regression.json` exactly (aca2adb1…, 6fd01ae8…).

### 8. No actor perturbation — VERIFIED

`git diff 3f1545c HEAD` over all runtime/actor/dispatcher/contract paths: exactly three new
additive files (behavior.py, distill_behavior.py, shadow_experiment.py) plus tests/evidence.
Zero modification to any existing runtime file. Redpanda untouched.

## Section-3 behavior scoring

| # | Behavior | Score |
|---|---|---|
| 1 | Behavioral distillation | PASS (minor: plan_entry_count orphan field) |
| 2 | Chain-level behavioral picture | PASS |
| 3 | Human surface from machine facts | PASS (proof-grade) |
| 4 | Retroactive distillation, honest bounds | PASS |
| 5 | Shadow experiment | PASS with findings F1/F2 — mechanisms verified, prose inaccuracies |
| 6 | Regression | PASS |

## Section-10 rejection criteria — explicit check

| Criterion | Fires? |
|---|---|
| Schema not traceable to decision questions | NO |
| Human surface and machine facts can diverge | NO — single generator, byte-identical reproduction |
| Shadow signals fabricated or post-rationalized | NO — pre-committed definitions, byte-identical reproduction, post-hoc analysis disclosed |
| Raw thought-streams leak into public artifacts | NO — independently scanned |
| Retroactive coverage claims exceed retained evidence | NO — gaps and fixtures disclosed accurately |
| Actors perturbed | NO — additive-only diff |

## Mandatory corrections recommended (non-blocking)

1. Fix the "`tool_target_detail_observed: false` for both harnesses" sentence in
   SHADOW-EXPERIMENT.md and SCHEMA.md — true for pi_acp only; opencode emits hollow rawInput
   (empty or cwd-only), and the corpus flag is `true`. The correct statement: neither harness
   emits usable tool-call targets.
2. Tighten the coverage metric (or add a second dimension) so hollow rawInput does not count
   as target detail — current definition over-reports for opencode-style dialects.
3. Optional: trace or drop `plan_entry_count` in the DQ map.

These corrections touch interpretive prose and metric refinement, not machine evidence;
they do not alter any shadow computation or verdict.
