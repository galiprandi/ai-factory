# Implementation CLAIM — MP-25 intake gatekeeper

This is an implementation claim, not acceptance evidence. An independent auditor must verify every statement empirically against the approved pitch `.factory/pitches/mp25-intake-gatekeeper.pitch.md`.

## Per pitch-section accounting

### 1. Intake contract (claimed implemented)

- New additive operational contracts:
  - `ai_factory.intake.submitted.v1` in `contracts/events/schemas/payloads/intake.submitted.v1.schema.json`: strict source-agnostic payload with exactly `title`, `work_text`, `target_repository`, and `base_branch`.
  - `ai_factory.intake.verdict_recorded.v1` in `contracts/events/schemas/payloads/intake.verdict_recorded.v1.schema.json`: strict machine-actionable verdict payload with `verdict`, `summary`, structured `feedback`, deterministic `mechanical_checks`, submission/routing echo, `base_commit`, and optional verbatim pass-through `acp_session_metadata` under ADR-001.
- Registry entries are additive in `contracts/events/registry/event-types.v1.json`; valid/invalid fixtures cover unknown fields, missing routing/text, invalid verdicts, missing feedback, and non-actionable feedback shape.
- No pitch structure is required by the schema. `work_text` is arbitrary text. The live corpus included both a shaped-like well-formed input and repeated one-sentence thin inputs.

### 2. Gatekeeper actor and repo-state contrast (claimed implemented)

- `gatekeeper.devin.v1` is registered in the operational default catalog `contracts/actors/actor-catalog.v1.json`; validation-only catalogs select cheaper harnesses without changing runtime code.
- `ai_factory_runtime/gatekeeper.py` contains the deterministic lifecycle support: repository acquisition through the MP-11 credentialed boundary, credential-free packaging, mechanical checks, verdict artifact validation, and byte-preserving positive transposition.
- The agent prompt in `ai_factory_runtime/gatekeeper.py` binds the actor to the validated buildability definition: a competent builder with repository access can execute using only engineering judgment, without inventing product decisions. It requires actual repository inspection, forbids pitch-structure assumptions, forbids intention/value/priority/product-merit judgment, and forbids rewriting input.
- Real evidence shows repo-state grounding, not shallow text matching. Examples in `.factory/evidence/mp25/validation/20261224-211315Z-c870bf61/harness-results.json` cite inspected files, validation surfaces, base commit `106f82d7312036ffc001a6ee15f1084c4f24e71b`, contracts, tests, and repository validation behavior. The end-to-end positive verdict in `.factory/evidence/mp25/e2e/20261224-210827Z-3b23ca3a/e2e-proof.json` cites the absent target file, lack of ignore blockage, and the exact validation surfaces in `galiprandi/sudoku`.

### 3. Automatic construction trigger (claimed implemented)

- Dispatcher wiring in `ai_factory_runtime/dispatcher.py` routes gatekeeper actors through `_run_gatekeeper_lifecycle` and then `_apply_gatekeeper_outcome`.
- A `buildable` verdict mechanically publishes exactly one `ai_factory.pitch.approved.v1` fact caused directly by the verdict. `pitch_text` is routing frontmatter plus the submitted `work_text` byte-for-byte; no rewriting or semantic reshaping occurs.
- Live end-to-end proof:
  - positive verdict `aa16482c-855c-4ec3-a66c-51639bca7f78` caused pitch `9fac1b08-a5fe-4015-a5f0-7725cb4188a4`;
  - that pitch automatically triggered builder completion `3ad6c9f1-11e5-4402-85be-6eb1572f03e9` on `galiprandi/sudoku`;
  - PR <https://github.com/galiprandi/sudoku/pull/25> was opened, audited green, and merged automatically as merge commit `21fe306b85463b0c4b726580b38e751a9580ba1a`.
- The same proof artifact verifies `exactly_one_positive_trigger: true`, `positive_trigger_count: 1`, and `terminal_status: merged`. It also verifies that the transposed pitch bytes are exactly the expected routing prefix plus the re-entry `work_text` unchanged.
- Existing governance-level `pitch.approved` ingestion remains intact. The chain resolver treats any `pitch.approved` as the audit boundary whether it is governance-rooted or gatekeeper-caused; regression tests cover both.

### 4. Structured feedback facts and re-entry (claimed implemented)

- Negative verdict facts carry structured `kind`/`message`/`action` plus optional `target`; the dispatcher never emits a rejection artifact unless artifact validation proves every negative/uncertain feedback item is present and machine-shaped.
- Live negative example: submission `b4ea5cf8-655c-4191-8b0f-225fe0bcf8af` referenced missing `src/definitely_missing_mp25_0827ccc81d.py`; verdict `4903b83b-21a2-4eb1-b8a2-99d4c5473ac8` was terminal `not-buildable` feedback explaining exactly that the path was treated as existing but absent, with the action to correct the path or explicitly request creation.
- Live re-entry proof: submission `fe84f4c1-0c86-40fb-b8ec-b0b61fd87e85` has `causationid` exactly equal to that rejecting verdict id and the original correlation id. `reentry_causally_linked: true` in the proof artifact. That re-entry built, audited, and merged.
- Validation corpus feedback quality is exposed verbatim, not merely counted. In the final run every emitted feedback item was mechanically actionable: counts per case were 3/3, 2/2, 3/3, 2/2, 1/1, 4/4, 1/1, and 3/3. The auditor should read the actual feedback text, especially hollow-scope and judgment-call feedback, because semantic quality cannot be reduced to shape counts.

### 5. Uncertainty escalation (claimed wired; live semantic occurrence not observed)

- An `uncertain` verdict is never converted to buildable/not-buildable. `_apply_gatekeeper_outcome` constructs exactly the existing `human_intervention.requested` fact, deduplicated through the same intervention machinery used by the rest of the factory.
- Offline integration evidence is now stronger than a direct unit mock: `tests/test_dispatcher_gatekeeper.py::test_execute_record_uncertain_verdict_reaches_terminal_human_intervention` runs dispatcher record execution with a valid uncertain artifact and observes one verdict plus one intervention, no pitch trigger, and terminal `escalated` record state.
- Honest limitation: no live semantic gatekeeper session in either validation run returned `uncertain`. The judgment-call corpus case was expected to be uncertain but was instead judged `not-buildable` with repo-grounded feedback. Therefore live LLM-produced uncertainty escalation is **not** claimed; the wiring is claimed and integration-tested, while an actual uncertain semantic exemplar remains unobserved.

### 6. Layered economy (claimed implemented)

- Deterministic first layer:
  - explicit existing-file references are extracted conservatively and checked against the cloned repository;
  - mutually impossible explicit file-cardinality constraints are detected mechanically;
  - routing syntax and declared base-branch existence are checked mechanically.
- Objective hard failures emit a complete deterministic `not-buildable` verdict with no agent container and zero semantic tokens. In the final validation run this happened for:
  - `corruption-broken-existing-reference` — 0 tokens;
  - `corruption-self-contradiction` — 0 tokens.
- Everything mechanical cannot decide goes to the standard ephemeral ACP actor runtime. Hollow-scope and judgment-call cases consumed real semantic sessions because deterministic mechanics could not honestly decide them.
- The first end-to-end negative likewise consumed 0 semantic tokens; the positive re-entry semantic verdict consumed 113,924 agy `totalTokens` (28,760 input, 3,139 output under the artifact's disclosed accounting fields).

### 7. Validation harness (claimed implemented, with published failure)

Final harness evidence: `.factory/evidence/mp25/validation/20261224-211315Z-c870bf61/harness-results.json`.

Measured results, exactly as published by the harness:

- positive pass rate: **4/4 = 1.0**;
- corruption detection rate: **3/3 = 1.0**;
- missing verdicts: **0**;
- expectation mismatches: **1** — `judgment-call-uncertainty` was expected `uncertain` but observed `not-buildable`;
- repeated thin-buildable judgments: **3/3 buildable**, distinct verdict count 1, agreement rate 1.0. This is zero observed variance over a small three-judgment sample, not proof that variance cannot occur;
- all four positive cases produced observed positive trigger facts in the validation catalog, which intentionally has no builder reactor so corpus measurement does not spend construction tokens;
- systematic corruptions were present and detected: broken existing reference, hollow scope, and self-contradiction;
- format variance was present: one shaped-like well-formed input plus three identical thin one-sentence buildable inputs;
- no result was hidden or rewritten. Earlier partial/failed harness evidence directories are also committed under `.factory/evidence/mp25/validation/`.

Cost accounting from the final run:

- all 8 emitted verdicts: 1,105,974 agy `totalTokens`, mean **138,246.75 totalTokens per verdict**; input total 228,372 (mean 28,546.5), output total 25,179 (mean 3,147.375);
- the 6 verdicts requiring semantic sessions: mean **184,329 totalTokens**, mean input 38,062, mean output 4,196.5; range 84,514–269,239 totalTokens;
- the 2 mechanically decided verdicts: 0 semantic tokens each;
- `totalTokens` in this agy dialect includes cached-read context occupancy. Input/output are disclosed separately; this is token-footprint accounting, not a dollar-cost claim. No fallback estimation was used.

### 8. Regression and non-perturbation (claimed green)

- `./validate.sh`: **517 tests passed**, offline no-network evidence PASS, run after the final README/harness documentation correction.
- MP-20 economics reproducibility re-run: usage raw, usage summary, and economics tables byte-identical; analysis identical except `generated_at`. Evidence: `.factory/evidence/mp25/mp20-economics-reproducibility.json`.
- MP-23 behavioral distillation re-run: all four outputs byte-identical. Evidence: `.factory/evidence/mp25/mp23-distillation-reproducibility.json`.
- The live end-to-end chain exercised existing builder → auditor → merger behavior through merge. Builder, auditor, and merger agent prompts/contracts were not redesigned; the only auditor-side runtime correction was chain-boundary resolution so a gatekeeper-caused pitch remains the correction-chain boundary.
- Existing governance-level `pitch.approved` remains a valid chain entry. Offline regression coverage includes legacy chain behavior and the gatekeeper-caused variant.

## End-to-end evidence details

Primary proof: `.factory/evidence/mp25/e2e/20261224-210827Z-3b23ca3a/e2e-proof.json` plus dispatcher log in the same directory.

- 8-fact causal chain: negative intake submission → negative verdict → causally linked re-entry submission → positive verdict → exactly one pitch trigger → implementation completion → audit completion → merge completion.
- terminal status: `merged`; terminal reason: positive re-entry chain reached automatic merge completion.
- PR: <https://github.com/galiprandi/sudoku/pull/25>; delivered commit `5090567bc1be97b4b7f0f49038ff9bf9520ce9ff`; merge commit `21fe306b85463b0c4b726580b38e751a9580ba1a`.
- positive work was deliberately small and objective: create a unique two-line Markdown proof file and modify nothing else.

Correction evidence, not hidden: the first end-to-end attempt `.factory/evidence/mp25/e2e/20261224-210540Z-766aed20/dispatcher.log` exposed a real chain-resolution defect after the builder opened PR #24. The audit walker continued upstream beyond the gatekeeper-caused pitch into intake history and failed. The fix in commit `42c7e24` makes any `pitch.approved` the audit boundary. The second live run then completed through merge.

## No-go accounting

- **No intention/value/priority/product-merit judgment**: prompt prohibition plus deterministic artifact rejection of prohibited phrases. Final evidence scan found no such phrase in MP-25 verdict artifacts. This is enforcement against listed machine-recognizable phrases plus semantic prompt custody, not a proof that every possible natural-language paraphrase is mechanically impossible.
- **No input rewriting**: positive transposition is byte-exact and verified in unit tests and the live e2e artifact.
- **No rejection without actionable feedback**: schema and artifact validation require feedback for negative/uncertain verdicts; final harness feedback items were all machine-actionable. Semantic adequacy must be independently read by the auditor.
- **No pitch-structure assumptions**: schema accepts arbitrary `work_text`; thin inputs passed; prompt explicitly forbids assuming pitch shape.
- **No blocking non-mechanical cases without human escalation**: non-mechanical runtime failures use existing retry/escalation machinery; semantic judgment calls that return `uncertain` route to intervention. The one judgment-call mismatch was a decisive semantic `not-buildable`, published rather than coerced.
- **No validation theater**: the mismatch is published in the main rates. Earlier partial harness/e2e evidence is committed. The final numeric pass/detection rates are high but not claimed as perfect overall because expectation mismatch count is 1.
- **No modification of builder/auditor/merger behavior**: their actor roles, prompts, contracts, and completion semantics were not redesigned. The audit chain boundary correction is disclosed above; it was necessary composition wiring exposed by live evidence.

## Honest limitations and deviations

1. **No live semantic `uncertain` exemplar.** Escalation choreography is integration-tested, but the semantic actor never returned uncertain in live corpus runs. This is the largest evidence gap.
2. **Harness/model coverage.** The validation and e2e proofs intentionally use agy for gatekeeper/builder cost economy while keeping devin auditor/merger in e2e. The default operational gatekeeper devin image was built locally (`.factory/evidence/mp25/gatekeeper-devin-image-build.log`, inspect file), but no live devin gatekeeper verdict was run. Harness selection remains catalog data; core runtime has no harness-name branching.
3. **Cost is token footprint, not currency.** agy `totalTokens` includes cached-read context occupancy; native cost was absent. Input/output totals are published separately.
4. **Variance sample is small.** Three repeated thin judgments all agreed; this measures the sample but does not establish stability in general.
5. **Contradiction mechanics are narrow.** Only high-precision explicit file-cardinality contradiction is deterministic. General natural-language contradiction remains semantic. This is deliberate fail-safe layering, but it means not all contradictions are zero-token.
6. **Invalid or inaccessible target repositories during clone remain preparation failures/escalations rather than feedback verdicts.** A missing declared base branch after successful clone is mechanical feedback; distinguishing nonexistent/private/infrastructure clone failure causes was not reduced to a submission verdict in v1.
7. **Semantic quality cannot be mechanically proven.** Feedback artifacts are verbatim in evidence for audit reading. Shape counts are not quality acceptance.
8. **Validation corpus target was `galiprandi/ai-factory`; e2e target was `galiprandi/sudoku`.** Both are real repositories and real clones, but corpus generality beyond those repositories is unproven.

## Credential scan and public hygiene

- `.factory/evidence/mp25/credential-scan.json`: zero credential-shaped hits in MP-25 evidence, including full bus-fact evidence carrying pass-through ACP metadata.
- Repository-wide scan found only pre-existing intentional fake redaction-test fixtures in test evidence/test files; no real credential material identified.
- Gatekeeper workdirs are scan-verified credential-free before container use; receipts record zero token occurrences.

## Commits

- `4bb2ef9` — intake event contracts.
- `003242e` — gatekeeper lifecycle primitives and catalog entry.
- `574d717` — interrupted dispatcher/gatekeeper checkpoint, subsequently completed/corrected.
- `de93d03` — deterministic mechanics tests and reference extraction fix.
- `4542236` — wiring tests and live validation harness scaffolding.
- `d9a8fe5` — operator docs, deterministic contradiction layer, validation scoring correction.
- `42c7e24` — gatekeeper-caused pitch audit-chain boundary fix.
- `106f82d` — uncertainty escalation integration test.
- `99be916` — live validation/e2e evidence, reproducibility artifacts, credential scan.
- Final claim commit follows this document.
