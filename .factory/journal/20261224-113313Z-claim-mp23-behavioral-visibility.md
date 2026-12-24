# CLAIM: MP-23 behavioral visibility — implementation complete

Builder implementation claim, not acceptance evidence. Pitch: `.factory/pitches/mp23-behavioral-visibility.pitch.md`.

## What was built

1. **Behavioral distiller** — `ai_factory_runtime/behavior.py`: deterministic offline pure
   functions transforming raw ACP session updates into structured per-job behavioral facts.
   Harness-agnostic core schema with vendor observations isolated under `vendor_enrichment`.
2. **Corpus pipeline** — `scripts/distill_behavior.py`: scans operator-local job-record roots,
   deduplicates, distills, aggregates chains, renders the human surface. No timestamps embedded;
   double-run byte-identical output verified.
3. **Chain-level aggregation** — `.factory/evidence/mp23/behavioral-chains.json`: 36 chains,
   each with per-role behavioral rows (builder/auditor/merger), linkage basis disclosed per job.
4. **Human surface** — `.factory/evidence/mp23/behavioral-surface.md`: generated FROM the machine
   facts by the same pipeline run; no parallel hand-edited implementation exists or can diverge.
5. **Retroactive corpus** — 95 job records distilled across mp1213/mp14/mp15/mp1617/mp18/mp19/
   mp20/mp21-corrections/mp22 roots; per-root coverage in `distillation-manifest.json`.
6. **Shadow experiment** — `scripts/shadow_experiment.py` + `shadow-experiment.json` +
   `SHADOW-EXPERIMENT.md` (analysis below).
7. **Schema traceability** — `SCHEMA.md` + machine-enforced `DECISION_QUESTIONS` embedded in
   every fact.

## Schema design rationale (which questions drove which fields)

Five decision questions, documented in `SCHEMA.md` and enforced by test:

- DQ1 looping/stuck detection → repetition run lengths, distinct signature counts, error counts,
  duration, think/act ratio.
- DQ2 builder process risk (arbiter) → tool inventory by kind, exec verbs (first token only),
  edit targets, error rate, permission denials.
- DQ3 audit rigor → diff-read and validation-exec boolean observations, read target counts.
- DQ4 behavioral cost shape → per-usage-update trajectory, thought/message character measurements.
- DQ5 harness dialect coverage → the `coverage` dimension itself plus isolated vendor enrichment.

Schema was not designed from data availability: the dialect gaps (pi-acp/opencode emit no
`rawInput`) surfaced as coverage findings (`tool_target_detail_observed: false`), not schema
weakening.

## Corpus coverage achieved

95 jobs, 36 chains. Honest gaps: mp1213 jobs are echo-fixture actors (dialect data points, not
behavioral evidence); mp21 exp chains retained almost no full job records (crash-injection
fixtures only, in mp21-corrections); several chains are partial because operator-local retention
is incomplete — all disclosed per-root in the manifest. Nothing smoothed over.

## Shadow experiment results (the interesting part)

- **SQ1 audit rigor — 20/20 agreement, positive-null**: every pass verdict behaviorally supported;
  all 28 auditor jobs read the diff, 22/28 also ran validation-like commands; even the 2 reject
  verdicts show verification behavior. Current audit quality is genuine, not rubber-stamping —
  previously invisible positive evidence. Signal has no discriminative power because behavior is
  uniform; its future value is as a drift detector.
- **SQ2 anomaly detection — 8/22 agreement, informative failure**: naive repetition/error signals
  fail for two measurable reasons: (a) era confounding of outcome labels (24/36 chains predate the
  merger, so non-merge is era-normative); (b) cross-harness false positives — pi-acp/opencode
  builders were flagged on clean-merge chains because their dialect emits no tool-call targets,
  collapsing repetition signatures. The one genuinely repetitive devin builder WAS a troubled
  chain (true positive). Also: chain 09eefa35 struggled without looping — struggle ≠ repetition.
- **SQ3 self-validation — null result**: 18/20 builders self-validated (first-pass rate 0.889);
  the 2 that didn't also passed (1.0). No variance to explain; question stays open.

Meta-finding: the most valuable output is negative knowledge — active behavioral consumption
requires dialect-normalized targets and era-normalized outcome labels before it can be trusted.

## Regression evidence (`.factory/evidence/mp23/`)

- `python -m unittest`: 485 tests OK.
- `./validate.sh`: PASS including no-network offline suite.
- Economics byte-identical: usage raw + summary byte-identical, derived tables byte-identical,
  analysis identical except `generated_at` (`regression.json` with sha256 pairs).
- No actor perturbation: diff touches only additive files (`behavior.py`, two scripts, one test
  file, evidence). No runtime hot path, no bus contract, no dispatcher change. Redpanda untouched.

## Deviations and limitations

1. Chain linkage relies on `pitch_event_id` in audit/merger sidecars where present; jobs without
   sidecars fall back to unlinked grouping — basis disclosed per job row.
2. The distiller's verification detection scans raw text but emits booleans only; detection
   looseness (e.g. SQ3 near-uniform self-validation) cannot be fully excluded and is disclosed
   as a possible measurement artifact.
3. Title/path excerpts are bounded (120/160 chars) and secret-shape scanned; the committed corpus
   longest string is 117 chars (a source path). Zero redactions fired, zero secret patterns found.
4. SQ2/SQ3 shadow definitions were pre-declared in code; the era-confounding analysis is
   post-computation analysis of why the pre-declared signal failed — the original computation
   stands unaltered in `shadow-experiment.json`.
5. mp14/mp15 chains overlap (same pitch events across evidence roots); chains group honestly
   across roots rather than fabricating per-MP separation.

No acceptance claimed. Audit basis artifacts: everything under `.factory/evidence/mp23/`,
`ai_factory_runtime/behavior.py`, `scripts/distill_behavior.py`, `scripts/shadow_experiment.py`,
`tests/test_behavior.py`.
