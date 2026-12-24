# MP-23 shadow experiment — evidence

Mode: **shadow-only**. Nothing in the factory consumed these signals; no decision changed.
Computation: `scripts/shadow_experiment.py` over `behavioral-facts.jsonl` / `behavioral-chains.json`;
machine-readable output in `shadow-experiment.json`. Signal definitions were fixed in the script
before outcome inspection and are not altered in this report. Null and negative results are reported
as-is.

## Decision questions tested

- **SQ1 — audit rigor**: is a PASS verdict behaviorally supported by auditor verification
  (diff read or validation execution observed in the auditor's own stream)?
- **SQ2 — looping/anomaly**: does a simple behavioral anomaly flag (repetition run ≥ 3 or tool
  error rate ≥ 0.2) track troubled chain outcomes?
- **SQ3 — builder self-validation**: do builders who behaviorally validate before delivering
  pass audit on the first attempt more often than those who do not?

## Results (from `shadow-experiment.json`, 36 chains distilled)

### SQ1 — agreement 20/20, but no discriminative power (positive-null)

All 18 audited PASS verdicts were behaviorally supported. Across all 28 auditor jobs in the
corpus, every one read the diff; 22 of 28 also executed validation-like commands (the remaining
6 are diff-read-only, mostly early mp15-era audits). The 2 REJECT verdicts (mp1617 failure
fixtures, correctly rejected) were *also* behaviorally supported — auditors verified in those too.

Finding: **audit verdicts in the observed corpus are never rubber-stamps in behavioral terms.**
The shadow signal agrees with every actual decision, but because verification behavior is uniform,
the signal carries no discriminative information. For the current auditor (devin) the factory's
trust in audit verdicts is behaviorally justified; a rigor signal would only become valuable as a
*drift detector* (alarm if a future audit lacks verification behavior), not as a per-chain judgment.

### SQ2 — agreement 8/22: the naive anomaly signal fails, for two measurable reasons

Disagreement decomposes into two distinct, honest failure modes:

1. **Era confounding of the outcome label (dominant mode).** "Troubled" was pre-declared as
   not-merged OR multiple attempts OR non-pass verdict. But 23 of 36 chains are pre-merger-era
   (chains composed entirely of mp1213/mp14/mp15/mp1617 job records, before the automated
   merger operated end-to-end in mp18) — for these chains non-merge is
   era-normative, not evidence of trouble. Restricted to merger-era chains the
   signal still only agrees 4/9.
   Lesson: behavioral anomaly detection cannot be validated against era-confounded outcome labels;
   a future shadow round needs era-normalized outcome definitions declared up front.

2. **Cross-harness false positives (dialect artifact).** The only clean-merge chains flagged
   anomalous are the pi-acp (max_run 3) and opencode (max_run 6) builders — both merged cleanly.
   Cause is visible in the distilled coverage facts: pi-acp emits **no `rawInput`** at all on
   tool calls (`tool_target_detail_observed: false`, and no rawInput presence either), while
   opencode emits **hollow `rawInput`** — empty dicts for read/edit/search calls and
   `{"cwd": …}` alone for execute calls, with no commands or paths (`tool_target_detail_observed:
   false` under the schema-v2 tightened definition; only the loose presence flag is true).
   Either way neither harness emits usable tool-call targets, so repetition signatures collapse —
   three generic `read` calls look identical even when they read different files. devin exposes
   substantive rawInput, so its signatures are meaningful (the one genuinely repetitive devin
   builder, chain d4ef2aab, was indeed a troubled multi-attempt chain — a true positive). agy
   also emits substantive rawInput, but under capitalized keys the current extractor does not
   read, so agy signatures are under-populated in this corpus for pipeline reasons rather than
   harness reasons (documented in SCHEMA.md). Lesson: repetition-based anomaly detection is
   **only valid on harness dialects that expose tool-call targets in a form the pipeline
   extracts**. This is exactly the dialect-variance interaction MP-22 predicted, now
   demonstrated behaviorally rather than in usage accounting.

Note also: chain 09eefa35 shows a failure mode the signal misses entirely — a builder that
struggled (first attempt exit-error, retry, 1105s chain) without ever repeating itself.
Struggle ≠ looping; the naive signal conflates them.

### SQ3 — null result (valid finding)

18 of 20 audited chains had self-validating builders; the 2 non-self-validating builders also
passed first audit (rate 1.0 vs 0.889). There is no measurable difference — but the near-uniform
self-validation rate means there is almost no variance to explain. Either devin-era builders
validate as a matter of harness culture, or the validation-exec detector is loose enough to be
nearly always-on. The question cannot be answered with this corpus; it remains open for harnesses
with less disciplined defaults.

## Meta-finding

The most valuable output of the shadow round is negative knowledge: naive behavioral signals fail
in predictable, measurable ways (era confounding, dialect coverage collapse, struggle/loop
conflation). Any future active-consumption pitch must solve dialect-normalized target extraction
(or accept devin-only validity) and era-normalized outcome labels before behavioral adjudication
can be trusted. Meanwhile SQ1's uniform verification behavior is positive evidence about current
audit quality that was previously invisible.

## Corpus honesty

- 95 job records distilled, 36 chains aggregated; per-root coverage in `distillation-manifest.json`.
- mp1213 jobs are echo-fixture actors (no real reasoning stream) — included as dialect coverage
  data points, not behavioral evidence.
- mp18/mp20/mp22 operator-local roots are partially retained; chains with missing job records show
  as partial. `decision_evidence: absent` marks chains whose audit/merge sidecars were not retained.
- Raw streams never leave operator-local custody; committed artifacts contain counts, booleans,
  bounded target metadata, and sha256 linkage only (longest string in the facts corpus: 117 chars,
  a source path).
