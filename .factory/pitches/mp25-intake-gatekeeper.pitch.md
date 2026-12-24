# Pitch: MP-25 — intake gatekeeper: semantic buildability validation at the factory door

## 1. Validated final objective

The factory gains its first pre-construction actor: an intake gatekeeper that semantically validates whether incoming work — arbitrary descriptions from any source, not just shaped pitches — is buildable against the real repository state, before any construction tokens are spent. Positive verdicts trigger construction automatically; negative verdicts bounce with clear actionable feedback as bus facts; judgment calls escalate to the human. A synthetic validation harness proves detection capability measurably. Semantic input validation now mirrors semantic output validation (the auditor): quality in, quality out — what no deterministic pipeline can guarantee.

## 2. Problem and evidence

Today nothing protects the factory from unbuildable input. The experiment's clean history (zero bad pitches) is an artifact of human shaper custody — every pitch was shaped in conversation with full repo context. That custody ends the moment input arrives from sources that lack it: a PM filing a thin Jira story, another system, a human with outdated mental models referencing modules that don't exist or changed. MP-20 economics give the waste a price: ~117K tokens per build — a build doomed at intake burns all of it. The original decomposition map anticipated this actor (Gatekeeper/Intake Inspector, deferred); the future vision requires it: actors connect before the current chain, input sources multiply, trust in the source disappears. Round decisions journalized 2026-12-24.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Intake contract**: a new event contract for work submission — source-agnostic, carrying arbitrary work-description text plus minimal structured metadata. Distinct from existing contracts; additive to the event system.
2. **Gatekeeper actor**: registered in the actor catalog, reacting to submissions. Produces verdicts: buildable / not-buildable / uncertain. Buildability definition (validated): a competent builder with repo access can execute using only engineering judgment, without inventing product decisions. The actor must contrast the input against actual repository state — references, modules, APIs, assumptions.
3. **Automatic construction trigger**: positive verdicts trigger the build chain with no human gate. The wiring must be unambiguous — single path, no duplicate triggers, no breaking of existing chain entry (governance-level pitch.approved remains for experiment custody as journalized).
4. **Structured feedback facts**: negative verdicts are bus facts carrying clear, specific, actionable feedback — what is missing, what contradicts repo reality, what needs sharpening. Feedback quality is the product: vague rejection is failure. Re-entry is a new submission causally linked to the rejection verdict.
5. **Uncertainty escalation**: judgment calls route through the existing human-intervention machinery — never coin-flipped.
6. **Layered economy**: mechanical/deterministic verification first where possible (references that resolve or don't, internal contradictions mechanically checkable); semantic LLM judgment only for what mechanics cannot decide.
7. **Validation harness**: measurable evidence — real well-formed inputs must pass; systematic corruptions (broken references, hollow scope, self-contradiction, format variance from shaped pitch to thin story) must be detected with actionable feedback; detection/pass rates measured and published honestly, including failures.
8. Regression: tests green; existing pipelines reproducible; no perturbation of builder/auditor/merger actors.

## 4. High-level conceptual solution

The gatekeeper is the auditor's mirror at the door: where the auditor asks "does what was built correspond to the pitch," the gatekeeper asks "can this pitch be built at all, here, now." It never asks "should this be built" — intention judgment is not its jurisdiction. Its feedback loop makes intake quality improvable: bounced work returns sharper, and the bus records every cycle.

## 5. Included scope

- Intake contract, gatekeeper actor implementation, catalog wiring, verdict/feedback facts, escalation path, validation harness with published rates.
- Real end-to-end proof: live submissions through the chain — positive builds, negative bounces with feedback, one re-entry cycle.
- README/operator documentation of the intake surface.

## 6. No-gos

- No intention, value, priority, or product-merit judgment in any verdict — ever.
- No rewriting, fixing, or improving the input — verdicts and feedback only; auto-shaping collapses the role boundary.
- No rejection without specific actionable feedback.
- No pitch-structure assumptions — inputs are arbitrary work descriptions.
- No blocking of non-mechanical cases without human escalation.
- No validation-theater: the harness must include cases the gatekeeper gets wrong, published honestly — a perfect score is suspicious, not triumphant.
- No modification of builder/auditor/merger behavior — the gatekeeper composes with the existing chain.

## 7. Critical constraints

- Harness-agnostic like everything else; the gatekeeper itself runs through the standard ephemeral ACP runtime.
- Verdict facts must be machine-actionable (the build trigger consumes them mechanically) and human-readable (the feedback serves the submitter).
- Token economy: the gatekeeper's own cost per verdict must be measured and disclosed — it exists to save construction tokens, so its cost is part of the honest accounting.
- Public repo hygiene per established practice.

## 8. Builder freedoms

- Actor implementation internals; deterministic/semantic layering mechanics; verdict fact schema details within the actionable+readable constraint; harness corpus construction methodology.
- How repo-state contrast is performed (the actor has repo access in its container like any builder).

## 9. Rabbit holes and unknowns

- The buildability threshold is inherently judgment — the same input may verdict differently across runs. Variance across repeated judgments of identical inputs should be measured in the harness, not hidden.
- Thin inputs risk systematic rejection — if everything thin bounces, the gatekeeper either correctly defends or uselessly walls; the harness must include legitimately-buildable thin inputs.
- Feedback quality is semantic and hard to verify mechanically — the audit will read actual feedback artifacts.
- Wiring the positive verdict into the build chain touches trigger logic — uniqueness invariant violations are a real risk; ambiguous design here must stop and be reported.

## 10. Rejection criteria

Audit rejects if: any verdict judges intention/value/priority; the gatekeeper modifies input content; rejections lack specific actionable feedback; the harness lacks corruption cases or publishes only successes; positive verdicts don't actually trigger construction in the live proof; intake assumes pitch structure; judgment-call cases are auto-decided instead of escalated; verdict cost is undisclosed; existing chain behavior is perturbed.
