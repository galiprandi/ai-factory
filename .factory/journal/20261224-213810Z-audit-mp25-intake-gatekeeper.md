# Independent AUDIT — MP-25 intake gatekeeper

**Verdict: REJECT**

This audit independently inspected the approved pitch `.factory/pitches/mp25-intake-gatekeeper.pitch.md`, the MP-25 shaping/approval journals, ADR-001, the implementation claim `.factory/journal/20261224-212113Z-claim-mp25-intake-gatekeeper.md`, the implementation, the live bus, live GitHub, and the committed evidence. I did not trust the Builder claim.

The implementation passes most explicit rejection criteria and contains substantial real evidence. It is nevertheless rejected on one critical wiring violation: **the positive-trigger path is not duplicate-safe under the publisher's own acknowledged ambiguous-publication failure mode**. The pitch requires “single path, no duplicate triggers” (section 3). This is a clear in-scope violation, not a matter of taste.

## Blocking rejection finding

### R1 — A positive verdict can double-trigger construction after an ambiguous verdict publication

Concrete failure path established by code inspection:

1. `EventPublisher.publish` explicitly acknowledges that broker publication can be ambiguous: on acknowledgment timeout it raises while saying “The publish outcome is unknown and must be treated as a failure” (`ai_factory_events/publishing.py:247-257`). A broker write may already have happened even though the client observes failure.
2. The gatekeeper semantic path catches any verdict-publication exception and converts it to `completion-emission-failed` (`ai_factory_runtime/dispatcher.py:2265-2281`). The ordinary failure path then schedules another attempt (`ai_factory_runtime/dispatcher.py:2889-2938`).
3. `execute_record` goes straight from persisted retry state into `_run_job_lifecycle` (`ai_factory_runtime/dispatcher.py:2796-2815`). It does **not** first scan the bus for an already-caused verdict before rerunning a retry. The bus-reconciling logic exists only in startup interruption reconciliation (`ai_factory_runtime/dispatcher.py:416-498`), not in the normal in-process retry path used after `completion-emission-failed`.
4. If the first ambiguous publish actually wrote a positive verdict, the retry can produce a second independent positive verdict fact for the same submission. Because each verdict has a distinct event id, the positive-trigger dedupe in `_apply_gatekeeper_outcome` does not suppress the second trigger: it scans only for `pitch.approved` facts whose `causationid` equals the current verdict id (`ai_factory_runtime/dispatcher.py:2587-2601`). It does not dedupe by submission or by the stable subject `intake-build/<submission-id>`.
5. Each distinct positive verdict can therefore emit its own `pitch.approved` (`ai_factory_runtime/dispatcher.py:2602-2624`). Those pitch facts have distinct ids and causation ids, so the existing builder trigger dedupe treats them as distinct work. Result: duplicate construction for one intake submission.

This is not a theoretical impossibility demand for distributed exactly-once semantics. The system already has the bus-as-causal witness model and implements partial idempotent recovery; the missing piece is reconciliation before retrying after a publication outcome known to be ambiguous. The publisher itself names the outcome unknown. The current design converts that ambiguity into a fresh semantic attempt without checking whether the prior verdict became bus reality.

**Why this rejects:** the approved pitch makes “no duplicate triggers” part of the automatic-construction wiring requirement. The live happy path proved exactly one trigger, but the mechanism is not duplicate-safe in a disclosed failure mode.

Additional race note, not needed for the rejection: two dispatcher processes running the same catalog but different consumer-group ids can both consume the same submission and independently pass the scan-then-publish check before either positive pitch is visible. The harnesses themselves use per-run group ids. The internal dispatcher loop is serial (`ai_factory_runtime/dispatcher.py:245-249`, `2974-2979`), but I found no enforced or clearly documented singleton-dispatcher invariant that would make cross-process duplication impossible by construction. If single-instance operation is the intended invariant, it should be explicit; if not, positive triggering needs stronger cross-process idempotence.

## Non-blocking findings and verification results

### 1. No intention/value/priority judgment — PASS in inspected artifacts

- Prompt prohibition is explicit at `ai_factory_runtime/gatekeeper.py:364-419`, especially lines 370 and 391: no worth, value, priority, desirability, or product-merit judgment; wrong-headed but executable work remains buildable.
- Artifact validation mechanically rejects a list of prohibited phrases at `ai_factory_runtime/gatekeeper.py:66-80` and `192-199`.
- I read the actual emitted feedback in `.factory/evidence/mp25/validation/20261224-211315Z-c870bf61/harness-results.json` and `.factory/evidence/mp25/e2e/20261224-210827Z-3b23ca3a/e2e-proof.json`, not just the prompt. I also ran a term scan over all verdict summaries and feedback message/action strings in those artifacts: 46 validation texts and 20 e2e texts, zero hits for worth/value/priority/desirability/product-merit terms.
- The negative feedback speaks about missing execution information, repository mismatch, contradiction, and product decisions a builder would have to invent. That is buildability language, not product-merit judgment.

Caveat: the deterministic phrase list cannot prove jurisdiction for every possible paraphrase; the Builder correctly did not claim that it could. Actual emitted artifacts are clean.

### 2. No input rewriting — PASS

- `build_pitch_text_from_submission` appends `work_text` unchanged after mechanical routing frontmatter (`ai_factory_runtime/gatekeeper.py:218-233`).
- The unit test covers multiline/unicode text (`tests/test_gatekeeper.py:104-109`).
- I independently replayed the live smoke bus and compared submission `fe84f4c1-0c86-40fb-b8ec-b0b61fd87e85` with pitch `9fac1b08-a5fe-4015-a5f0-7725cb4188a4`: `pitch_text == routing_prefix + work_text` exactly. No trimming, normalization, rewriting, or repair was present.

### 3. Live end-to-end proof — PASS on the happy path

I independently replayed `ai-factory.smoke.v1` read-only through `replay_events` and found all eight claimed facts at consecutive offsets 227-234 with the claimed causal chain:

1. initial submission `b4ea5cf8-655c-4191-8b0f-225fe0bcf8af`;
2. negative verdict `4903b83b-21a2-4eb1-b8a2-99d4c5473ac8`;
3. causally linked re-entry `fe84f4c1-0c86-40fb-b8ec-b0b61fd87e85`;
4. positive verdict `aa16482c-855c-4ec3-a66c-51639bca7f78`;
5. exactly one pitch `9fac1b08-a5fe-4015-a5f0-7725cb4188a4`;
6. implementation `3ad6c9f1-11e5-4402-85be-6eb1572f03e9`;
7. audit `f50cf326-ec27-4405-8cd8-f430c2be0917`;
8. merge `68b1d9e1-5a05-4fac-990c-46721ddaeebe`.

A second independent bus count found exactly one direct child of the positive verdict: the single `pitch.approved` at offset 231.

Live GitHub verification with authenticated `gh api` confirmed:

- PR `galiprandi/sudoku#25` exists, is closed/merged, title matches the re-entry proof, head `5090567bc1be97b4b7f0f49038ff9bf9520ce9ff`, merge commit `21fe306b85463b0c4b726580b38e751a9580ba1a`, merged at `2026-12-24T21:11:02Z`;
- the PR has exactly one commit, `5090567bc1be97b4b7f0f49038ff9bf9520ce9ff` (`Add MP-25 intake proof for run 20261224-210827Z-3b23ca3a`);
- the merge commit exists on main with parent `0472fdd249f733aaae6e4168f8bf3cece487a06f`;
- the merged proof file bytes are exactly `# MP-25 intake proof\nrun_id: 20261224-210827Z-3b23ca3a\n`.

Unauthenticated GitHub API returns 404 because `galiprandi/sudoku` is private. That does not violate the pitch, but live verification required the user's authenticated gh session.

### 4. Validation harness honesty — PASS with limited-strength caveats

The final harness result is real evidence, not pure theater:

- corpus definitions are visible in `scripts/events/mp25_validation_harness.py:50-117`;
- inputs are published verbatim in each case report;
- positive pass rate 4/4 and corruption detection rate 3/3 are published alongside `expectation_mismatch_count: 1` (`.factory/evidence/mp25/validation/20261224-211315Z-c870bf61/harness-results.json:3963-3969`);
- the mismatch is not hidden: `judgment-call-uncertainty` was expected `uncertain` but observed `not-buildable`;
- I independently replayed all 8 validation verdicts from the live bus; all were present with the claimed verdicts. Every one of the 4 positive validation verdicts had exactly one pitch child; the 4 negative/not-buildable verdicts had neither pitch nor intervention children.

The corruptions are genuinely corrupt:

- broken reference: modifies explicitly “existing” `ai_factory_runtime/definitely_missing_mp25_harness.py`;
- hollow scope: “Improve the factory so it is better.”;
- contradiction: simultaneous exactly-one-file and zero-file constraints.

However, the corpus is weak evidence of generality. Three of the four positive cases are the same one-sentence input repeated for variance, so the 4/4 positive pass rate represents only two distinct positive inputs. Two of three corruptions are mechanically trivial and cost zero tokens; the only semantic corruption is blatantly hollow. This satisfies the pitch's minimum harness requirement and honestly publishes a mismatch, but it does not strongly probe difficult near-boundary corruptions. Treat the perfect corruption detection rate as small-corpus evidence, not robust capability proof.

### 5. Feedback quality — PASS

Actual negative feedback is specific and actionable, not generic:

- Broken reference feedback names `src/definitely_missing_mp25_0827ccc81d.py` / `ai_factory_runtime/definitely_missing_mp25_harness.py`, states that the input treats it as existing although absent, and tells the submitter either to correct the path or explicitly request creation.
- Hollow-scope feedback identifies missing target subsystem, missing desired behavior, missing acceptance boundary, and unbounded scope; it names concrete repository areas and asks for exact files/APIs/actors plus testable done criteria.
- Contradiction feedback states the mutually impossible file-change constraints and asks for reconciliation before resubmission.
- The judgment-call feedback identifies concrete validation layers/files/functions and explains exactly which product/policy choices the text leaves unspecified.

This meets the pitch's “feedback is the product” requirement in the observed artifacts.

### 6. Uncertainty escalation — wiring PASS, live exemplar absent

`uncertain` verdicts are not auto-converted. `_apply_gatekeeper_outcome` publishes the existing `human_intervention.requested` fact and never publishes a pitch for uncertainty (`ai_factory_runtime/dispatcher.py:2630-2664`).

The integration test `tests/test_dispatcher_gatekeeper.py::test_execute_record_uncertain_verdict_reaches_terminal_human_intervention` is meaningful offline choreography evidence: it executes a dispatcher record with a valid uncertain artifact, publishes one verdict, publishes one intervention, publishes no pitch, and leaves the record terminally escalated.

No live semantic uncertain exemplar exists. This is honestly disclosed. I do not reject on that absence because the approved end-to-end proof explicitly required positive, negative, and re-entry cycles, not a live uncertain cycle; but it remains an evidence gap.

The judgment-call mismatch deserves shaper awareness: I read the input and the verdict. The gatekeeper's `not-buildable` decision is defensible because the input leaves policy choices and acceptance boundaries unspecified; it does not look like a coin flip. The corpus label “expected uncertain” may itself have been too prescriptive.

### 7. Cost disclosure — PASS as disclosure; economic paradox not established

The cost constraint required measurement and disclosure, and that is satisfied:

- final harness evidence reports 1,105,974 agy `totalTokens` across all 8 verdicts, mean 138,246.75; input total 228,372 and output total 25,179; mechanical verdicts are zero-token; semantic-only mean is 184,329 (`.factory/evidence/mp25/validation/20261224-211315Z-c870bf61/harness-results.json:3776`, `3950`);
- `token_shape_note` explicitly says agy `totalTokens` includes cached-read context occupancy;
- `ai_factory_runtime/usage.py:71-98` uses ACP PromptResponse usage only and no fallback estimation.

The apparent paradox — gatekeeper mean footprint higher than the MP-20 mean full increment (~117K) — is **not yet a valid economic conclusion**. MP-20 devin-dialect `totalTokens` and agy `totalTokens` are not obviously commensurable: in the inspected agy job log, cached-read occupancy is large and additive in `totalTokens` (for example one thin verdict: 159,080 cached-read, 38,740 input, 3,866 output, 2,072 thought, 201,686 total). MP-20 economics separately price cached input at a discounted rate. A uniform price-weighted or dialect-normalized comparison is needed before claiming that intake costs more than construction. For shaper awareness: the paradox is a prompt for future economics work, not proof of negative ROI.

### 8. Mechanical/semantic layering — PASS

- Mechanical checks are genuinely deterministic: conservative explicit path extraction and existence checking, narrow explicit file-cardinality contradiction detection, and routing/base-branch checks (`ai_factory_runtime/gatekeeper.py:55-131`, `240-327`).
- The two zero-token validation cases were truly mechanical: hard failures were present, no agent container ran, and offline tests assert `runtime.run_job` is not called for objective mechanical failure.
- General natural-language contradiction remains semantic; that narrower deterministic scope is honestly disclosed and is fail-safe rather than counterfeit mechanics.

### 9. Regression and reproducibility — PASS

I ran `./validate.sh` myself in this worktree:

```text
NO-NETWORK OFFLINE EVIDENCE: PASS (all offline tests passed with Python-level network access hard-disabled)
Ran 517 tests in 5.625s
OK
```

I also verified the reproducibility artifact hashes against the committed files:

- MP-20 usage raw `aca2adb1...`, usage summary `6fd01ae8...`, economics tables `b4ebefd0...` all match `.factory/evidence/mp25/mp20-economics-reproducibility.json`;
- all four MP-23 distillation outputs match the claimed SHA-256 values in `.factory/evidence/mp25/mp23-distillation-reproducibility.json`.

### 10. Audit chain-boundary defect — pre-existing assumption exposed, fix correct

The first e2e attempt log shows the auditor walking past the gatekeeper-caused pitch into intake lineage and failing at the root intake submission: “no causation and not a pitch” after PR #24 had opened (`.factory/evidence/mp25/e2e/20261224-210540Z-766aed20/dispatcher.log`, especially lines 21-27).

The root cause was a pre-existing audit walker assumption that a pitch boundary is recognizable only by absence of causation. MP-25 created the first valid caused pitch, exposing that latent assumption; MP-25 did not introduce the walker defect itself. Commit `42c7e24` correctly makes any `pitch.approved` the boundary regardless of causation (`ai_factory_runtime/audit.py:97-106`), with regression coverage in `tests/test_audit.py:94-101`. Governance-rooted pitches remain supported.

### 11. No-gos sweep — otherwise clean

- Intake schema accepts arbitrary `work_text` plus minimal routing metadata and explicitly does not require pitch structure (`contracts/events/schemas/payloads/intake.submitted.v1.schema.json`). Prompt repeats the no-pitch-structure requirement.
- No builder/auditor/merger prompts or actor implementations were redesigned. In the MP-25 diff, the only existing actor-side runtime file changed is `ai_factory_runtime/audit.py` for the chain-boundary fix.
- Core runtime gatekeeper/dispatcher code contains no harness-name branching. Harness selection is catalog data. The only harness names in core-adjacent runtime code are pre-existing behavioral-distillation dialect comments/logic outside the gatekeeper execution path.
- My independent scan of `.factory/evidence/mp25` found zero credential-shaped hits for GitHub/OpenAI/Google/AWS/Slack/Bearer/private-key patterns. Repository-wide grep hits were intentional fake redaction-test fixtures only.

### 12. Catalog and wiring uniqueness — PASS inside one catalog/process

- Operational catalog: exactly one reactor to `ai_factory.intake.submitted.v1` (`gatekeeper.devin.v1`) and exactly one reactor to `ai_factory.pitch.approved.v1` (`builder.devin.v1`).
- MP-25 e2e catalog: same uniqueness with agy gatekeeper/builder.
- Validation catalog intentionally contains only the gatekeeper, so positive trigger facts do not spend construction tokens.
- Catalog loading rejects duplicate event-type ownership (`ai_factory_runtime/catalog.py:247-250`), and `./validate.sh` passes those tests.

This does not solve the cross-process or ambiguous-publication duplication described in R1.

## Required correction direction (not implementation)

The Builder should repair the retry/idempotence boundary rather than hiding it. At minimum, before retrying a gatekeeper record after completion-emission failure, the dispatcher must reconcile bus reality for a completion already caused by that record and fold it into the same terminal outcome path instead of rerunning blindly. Positive-trigger idempotence should also consider the stable submission subject, not only the current verdict id, or otherwise prove that duplicate verdicts cannot reach trigger application. Any fix needs offline fault-injection tests for ambiguous verdict publication and re-audit.

## Items for shaper awareness/adjudication

1. R1 is a clear Builder correction inside the approved pitch; no reshape appears necessary.
2. The live absence of a semantic `uncertain` exemplar remains an evidence gap, though not a rejection under the approved end-to-end wording.
3. The judgment-call corpus expectation may have been wrong; the observed decisive not-buildable verdict is defensible. Shaper may want to refine what counts as a genuine uncertainty fixture.
4. The cost paradox is not proven because token dialects are non-comparable; future economics should use price-weighted or normalized usage rather than raw `totalTokens` across harnesses.
5. The validation harness is honest but weak: mostly easy corruptions and repeated identical positive inputs. Future work should strengthen near-boundary cases rather than treating 3/3 as robust detection capability.
6. If single-dispatcher operation is an architectural invariant, it should be documented/enforced explicitly; otherwise cross-process trigger idempotence needs design.

## Audit commands independently run

- `./validate.sh` — 517/517 green.
- Read-only replay of `ai-factory.smoke.v1` through `replay_events` — validated all e2e chain facts, validation verdicts, causality, exactly-one pitch child, and byte-exact positive transposition.
- Authenticated `gh api` reads of `galiprandi/sudoku` PR #25, PR commits, merge commit, merged proof file, and repository visibility.
- SHA-256 comparisons for MP-20/MP-23 reproducibility artifacts.
- Credential-pattern scan over `.factory/evidence/mp25` and repository grep cross-check.
- Harness-name grep over core runtime and catalog uniqueness inspection.
