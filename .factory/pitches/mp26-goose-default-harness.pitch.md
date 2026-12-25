# Pitch: MP-26 — goose-acp default harness, conditionally adopted after lifecycle proof

## 1. Validated final objective

Evaluate `goose-acp` as the factory's default ACP harness for every current ACP actor — builder, auditor, merger, and intake gatekeeper — and adopt it as the operational default only if real lifecycle evidence proves that the migration is safe. All four actors use the same deploy-selected model initially. The non-ACP fixture echo actor is unchanged.

Local validation may use the operator's private OpenAI-compatible gateway and model arrangement, but that arrangement is deployment detail, not factory architecture. Public documentation and the ADR must not present any specific local gateway or provider arrangement as a requirement or motivation.

## 2. Problem and evidence

The current operational default catalog runs builder, auditor, merger, and gatekeeper through the proprietary Devin harness (`contracts/actors/actor-catalog.v1.json`). That gives strong operational evidence but weakens the factory's goal of operating in arbitrary environments with open-source, maintainable, provider-agnostic harnesses.

Existing evidence establishes the relevant baseline:

- MP-22 proved that alternative ACP harnesses can be introduced through deploy-time catalog/image data without harness-named runtime-core branching, but it did not migrate the default (`.factory/pitches/mp22-harness-swap.pitch.md`, `.factory/journal/20261224-031500Z-claim-mp22-harness-swap.md`).
- OpenCode completed a real builder chain in MP-22, but subsequent comparison showed a much larger image/memory/token footprint than goose-acp in controlled probes. Those probes are shaping evidence only and must be reproduced as durable MP-26 evidence rather than treated as acceptance.
- pi-acp completed a builder chain in MP-22 but does not populate `PromptResponse.usage`, making it unsuitable as a default under the factory's no-fallback usage-accounting rule (`ai_factory_runtime/usage.py`).
- Pre-shaping controlled probes in this session showed goose-acp completing file read/write work, invoking the factory mediator through ACP stdio MCP, reporting `PromptResponse.usage`, and running with materially lower memory/token overhead than OpenCode. These results justify this experiment but are not sufficient adoption evidence.
- The current runtime surface is narrow and generic: initialize, session creation, prompt, optional mediated MCP pipe, auto-handled permission requests, and usage capture (`ai_factory_runtime/runtime.py`). The runtime already supports declarative auth/config mount locations without credential values in catalogs (`ai_factory_runtime/catalog.py`).
- MP-25 already supplies real validation machinery for the exact roles being migrated: a gatekeeper corpus harness and a live negative-bounce/re-entry/positive-build end-to-end proof (`scripts/events/mp25_validation_harness.py`, `scripts/events/mp25_e2e_proof.py`).

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **goose actor packaging**: `goose-acp` is packaged into actor image(s) usable by builder, auditor, merger, and gatekeeper. The goose binary/version is pinned and hash-verified. No credential or provider secret is baked into any image or committed file.
2. **Portable provider/auth configuration seam**: all four ACP actors can run through goose using one deploy-selected model. Provider endpoint, model, and authentication are deploy-time configuration/mount data, not runtime-core constants. The public contract is “goose plus operator-selected provider configuration”; no specific gateway is a factory dependency.
3. **Validation deployment**: a validation catalog selects goose for builder, auditor, merger, and gatekeeper while preserving the existing fixture actor unchanged. This validation deployment may use the operator's local OpenAI-compatible gateway. The operational default remains unchanged until the acceptance gates pass or the user explicitly authorizes migration after reviewing incomplete lifecycle evidence.
4. **ACP preflight evidence**: each distinct goose actor image/configuration used for the migration demonstrably completes ACP initialize/session/prompt, writes the expected probe artifact, invokes the factory mediator MCP tool successfully, and returns populated `PromptResponse.usage` fields.
5. **Gatekeeper behavioral evidence**: the MP-25 validation corpus, or a faithful adaptation that preserves its positive, repeated-thin, broken-reference, hollow-scope, self-contradiction, and judgment-call cases, runs against goose. Results are published honestly, including mismatches and token measurements.
6. **Full lifecycle evidence**: a real end-to-end proof runs negative intake bounce → causally linked re-entry → positive gatekeeper verdict → exactly one build trigger → goose builder implementation → goose auditor verdict → goose merger terminal outcome on the experimental target repository.
7. **Conditional default migration**: if every acceptance gate passes, `contracts/actors/actor-catalog.v1.json` selects goose for builder, auditor, merger, and gatekeeper; README operator documentation is updated; and `ADR.md` gains an append-only ADR explaining why goose was chosen. If a non-overridable gate fails, the default remains unchanged and the negative evidence is published instead of forcing success. If only the lifecycle chain is incomplete, the exact terminal evidence is escalated to the user and migration may occur only after explicit post-evidence authorization.
8. **Regression evidence**: the repository offline validation suite passes, existing Devin actor assets/catalogs remain available as fallback/control evidence, and no existing event contract or lifecycle semantic is weakened.
9. **Honest comparative account**: durable evidence records image size, memory observations where measurable, token usage by actor, native cost coverage/limitations, MCP behavior, failure modes, and any goose-specific adaptation required.

## 4. High-level conceptual solution

Treat goose as a deploy-time harness choice exactly as the factory's agnosticism thesis requires: actor image plus declarative catalog/config/auth mounts, with no harness-named branching in runtime core. Validate the whole actor set with the already-proven MP-25 semantic and lifecycle harnesses before flipping the operational default. Adoption is conditional on evidence, not preference. If the lifecycle chain cannot reach merge completion, the Builder must stop at the exact terminal stage, preserve honest evidence, and escalate the migration decision to the user rather than treating partial success as automatic acceptance.

## 5. Included scope

- goose-acp actor image build script(s), pinned version/hash verification, and catalog entries for validation.
- Any generic deploy-time configuration material needed to mount provider/model/auth settings read-only at runtime.
- Adaptation or parameterization of the existing MP-25 validation and end-to-end harnesses so they can run against the goose validation catalog.
- Durable evidence under `.factory/evidence/mp26/` and journal entries needed to preserve the outcome.
- Conditional update of the operational default catalog, README operator documentation, and ADR after acceptance gates pass. If the lifecycle chain is incomplete, those updates are allowed only after explicit post-evidence user authorization is recorded; all non-lifecycle safety gates remain non-overridable.
- Generic redaction/secret-safety test coverage if the chosen goose configuration format is not already covered by existing credential redaction behavior.

## 6. No-gos

- No specific local gateway or provider arrangement requirement in public documentation or the ADR.
- No credential values in the repository, images, catalogs, environment variables, logs, checkpoints, evidence, or journal entries.
- No new canonical use of deprecated plaintext secret locations; secret materialization must follow the repository's host-side transient-file pattern or an equally fail-closed operator seam.
- No harness-named branching in runtime core. Harness-specific packaging/config may live in actor image/catalog/deploy-time data only.
- No weakening of artifact validation, audit verdict validation, merge preconditions, intake feedback validation, or usage-accounting rules to make goose pass.
- No migration if usage is unavailable, the mediator path fails, secret/redaction safety fails, or lifecycle evidence is incomplete without explicit post-evidence user authorization.
- No deletion of existing Devin/OpenCode/agy/pi experimental assets solely because goose becomes default.
- No per-role model matrix in this MP: all four actors initially use the same deploy-selected model.
- No forced success, hidden failures, or semantic reinterpretation of escalation/failure as success.
- No change to the non-ACP fixture echo actor.
- No dependency on goose session fork/resume/load features outside the runtime's current narrow ACP surface.

## 7. Critical constraints

- Catalogs carry locations and non-secret configuration only; credential-shaped environment variable names remain prohibited.
- Any mounted goose configuration/auth material must be compatible with generic log/checkpoint redaction, or the redaction mechanism must be strengthened generically without harness-named branches.
- Public repository hygiene applies to all evidence and documentation. Local deployment details may appear only as non-secret technical facts where strictly necessary.
- The operational default flip and ADR are conditional outcomes. A failed validation is a valid experimental result but not a completed migration.
- The existing singleton dispatcher/topic invariants and MP-25 validation harness assumptions remain unchanged.
- Builder memory/CPU limits should not be tightened as part of this MP unless evidence proves safety; resource optimization is not the objective.

## 8. Builder freedoms

The builder may decide only:

- internal implementation details;
- implementation technique.

Additional explicit freedoms:

- whether one goose image is shared by all four actors or role-tagged images are built from the same pinned binary;
- exact goose provider configuration format, provided it remains deploy-time data and satisfies the secret/redaction constraints;
- whether MP-25 harnesses are parameterized or copied/adapted for goose validation;
- exact evidence artifact layout under `.factory/evidence/mp26/`;
- initial CPU/memory limits within the constraint that they are not tightened without evidence.

## 9. Rabbit holes and risks

- goose's file-based secret format may not align with the runtime's current generic redaction heuristics. This must be tested, not assumed.
- The correct endpoint/path shape for OpenAI-compatible providers in goose is easy to misconfigure. Validation must distinguish harness incompatibility from operator configuration error.
- goose may read files through shell rather than a dedicated read tool. Role-permission granularity is therefore weaker than OpenCode, but this MP does not attempt to solve role-permission hardening.
- A single successful build is weak semantic evidence. That is why the gatekeeper corpus and full lifecycle proof are both mandatory.
- Goose usage/cost dialect may differ from Devin/agy/OpenCode. Token counts must be recorded as protocol-reported data without inventing cross-harness commensurability.
- Native cost may be zero or unavailable depending on provider pricing configuration; absence or zero cost must be honestly classified rather than treated as proof of free operation.
- The merger may escalate rather than auto-merge. For a trivial proof file, failure to reach a terminal merge outcome means the migration gate did not pass; the evidence must still be preserved honestly.

## 10. Empirical done and acceptable evidence

Done is empirically proven when all of the following are true:

- `./validate.sh` passes after the implementation.
- The goose validation catalog loads through the existing strict catalog validation.
- ACP preflight artifacts show successful initialize/session/prompt, mediator invocation, expected file artifact, and populated `PromptResponse.usage` for the goose configuration used by actors.
- Gatekeeper corpus evidence shows, at minimum:
  - all expected buildable corpus inputs receive `buildable` verdicts and exactly one positive trigger each;
  - deterministic broken-reference and self-contradiction cases receive zero-semantic-token `not-buildable` verdicts;
  - hollow scope receives `not-buildable` with specific actionable feedback;
  - the judgment-call case is published exactly as observed and is either `uncertain` with intervention wiring or a defensible `not-buildable` with specific actionable feedback;
  - no verdict feedback uses intention/value/priority/product-merit judgment language prohibited by the MP-25 contract.
- End-to-end evidence executes the intended chain as far as reality permits and records the exact terminal stage: negative verdict bus fact, causally linked re-entry, positive verdict, exactly one resulting pitch trigger, implementation completion, audit pass, and merge completion for the trivial proof artifact. Merge completion is required for the ordinary acceptance path; if the chain stops earlier, the evidence must identify the exact blocker and the migration decision must be escalated to the user.
- Every goose ACP actor job in the lifecycle evidence has usage accounting populated from `PromptResponse.usage`; mechanical zero-token verdicts are explicitly identified as non-ACP outcomes.
- Evidence and job logs contain no plaintext provider credential. If a secret value is intentionally test-embedded for redaction validation, it is redacted before persistence.
- If all gates pass, the default catalog diff shows goose selected for builder, auditor, merger, and gatekeeper; README documents the generic operator setup; ADR contains a new append-only decision explaining the provider-agnostic adoption rationale.
- If any non-lifecycle gate fails, evidence shows the exact failed gate, the default catalog remains unchanged, and no goose ADR is added. If only the lifecycle chain is incomplete, evidence shows the exact terminal stage and either the default remains unchanged or an explicit post-evidence user authorization for migration is recorded in the journal before any flip.

Acceptable evidence:

- validation command output;
- harness result JSON under `.factory/evidence/mp26/`;
- dispatcher/job logs with redaction intact;
- bus/chain artifact summaries;
- image build/hash records;
- catalog/README/ADR diffs;
- explicit negative evidence if adoption fails.

## 11. Rejection criteria

The result must be rejected if:

- any runtime-core code branch names goose or otherwise special-cases it;
- any credential value is committed, baked into an image, placed in a credential-shaped environment variable, or persisted unredacted in logs/checkpoints/evidence;
- a specific local gateway or provider arrangement is documented as a factory dependency or adoption rationale;
- `PromptResponse.usage` is missing for any goose lifecycle actor job without an explicit mechanical-zero explanation;
- the mediator MCP path is not proven;
- validation corpus expectations are hidden, coerced, or rewritten after the fact;
- the end-to-end chain does not reach merge completion and the default is flipped without explicit post-evidence user authorization recorded in the journal;
- the ADR/README/default catalog are updated despite a failed non-overridable gate or without the required user authorization;
- Devin fallback assets are removed or existing lifecycle semantics are weakened;
- the implementation expands into per-role model matrices, permission-system redesign, resource-limit tuning, or harness feature work beyond this scope.

## 12. Shaper recommendation

State: **BET**

Evidence read or verified:

- `.factory/pitches/mp22-harness-swap.pitch.md` — alternative harness validation is intended to be deploy-time catalog/image data, not runtime-core branching.
- `.factory/journal/20261224-031500Z-claim-mp22-harness-swap.md` — MP-22 lifecycle evidence and packaging/auth findings.
- `.factory/pitches/mp25-intake-gatekeeper.pitch.md` — gatekeeper scope, validation, and rejection boundaries.
- `scripts/events/mp25_validation_harness.py` — existing real corpus harness for gatekeeper validation.
- `scripts/events/mp25_e2e_proof.py` — existing real negative/re-entry/positive lifecycle proof.
- `ai_factory_runtime/catalog.py` — strict declarative catalog validation and generic auth mount surface.
- `ai_factory_runtime/runtime.py` — generic ACP runtime surface, read-only mount injection, mediator wiring, and redaction mechanism.
- `ai_factory_runtime/usage.py` — no-fallback usage-accounting rule.
- Controlled pre-shaping probes from this session showed goose-acp usage reporting, MCP mediation, and low relative footprint; these are justification for the experiment, not acceptance evidence.

Strong objections:

- OpenCode has stronger native read-only/agent permission granularity and already has MP-22 lifecycle evidence. Choosing goose trades some role-level control for lower footprint and simpler operation.
- Goose has no factory lifecycle evidence yet; this MP is therefore a conditional migration experiment, not a mere documentation change.

Residual risks:

- goose semantic behavior in auditor/merger/gatekeeper prompts may differ enough to produce correction loops or escalations even when protocol compatibility is correct.
- Secret redaction may need generic strengthening depending on the selected goose auth format.
- A single positive lifecycle remains thin evidence for long-term builder quality, even with the gatekeeper corpus.

User-approved shaping decisions:

- The ephemeral container is accepted as the principal isolation boundary; strict harness-level read-only permissions are not a gate in this MP.
- Public documentation and the ADR remain provider-agnostic and must not canonically depend on a specific local gateway or provider arrangement.
- Merge completion is the ordinary acceptance gate, but incomplete lifecycle evidence may be escalated for explicit user judgment rather than automatically rejecting migration.

Approval: explicitly approved by the user as BET on 2026-12-25 after resolving those alignment questions.
