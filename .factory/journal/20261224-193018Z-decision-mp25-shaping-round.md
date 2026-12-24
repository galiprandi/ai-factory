# Decision: MP-25 shaping round — intake gatekeeper (buildability validation)

## Context

User selected a new actor over the supervision/UI/scale candidates: an intake gatekeeper validating that incoming work is buildable before construction. This resurrects the deferred Gatekeeper/Intake Inspector from the original decomposition map, now with sharper definition. Shaping discussion journalized live; user demanded strong adversarial discussion, which produced the key refinements below.

## Validated decisions

1. **Scope of judgment — buildability ONLY**: the gatekeeper never judges intention, user value, priority, or product merit. It judges exclusively whether the intention as stated can be built. Wrong-headed but well-formed work is not its problem.
2. **No nanny assumption**: submitters are assumed to know the project but may be outdated — referencing modules that don't exist or aren't as believed. Detecting that mismatch is core value, not pedantry.
3. **Input-source agnosticism**: inputs will be arbitrary work descriptions — Shape Up pitches today, Jira stories or any source tomorrow. The gatekeeper cannot assume pitch structure. Definition validated: **buildable = a competent builder with repo access can execute using only engineering judgment, without inventing product decisions**. Vagueness about *how* is builder freedom; hollowness about *what* is rejection.
4. **Position and sufficiency**: first containment net after a task enters the factory. **The positive verdict alone suffices to trigger construction** — no human approval gate inside the chain. This amends the founding covenant: explicit user approval still governs experiment-level BETs, but factory intake no longer waits for per-build human approval.
5. **Advisory-plus-mechanical**: automatic blocking only for objective mechanical cases; judgment calls escalate through the existing human-intervention machinery.
6. **Feedback is the product**: negative verdicts carry clear, actionable, structured feedback as bus facts — observable, auditable. Re-entry is a new submission causally linked to the rejection; intake correction cycles become measurable like audit correction cycles.
7. **New event required**: a submission/intake event distinct from existing contracts.
8. **Not a shaper**: independent actor, never rewrites or improves the input — only verdicts and feedback. Auto-fixing would collapse it into the Shaper role.
9. **Validation harness non-negotiable**: since no bad input ever entered the experiment historically, evidence requires a synthetic corpus — real good inputs (must pass), systematic corruptions (broken references, hollow scope, contradictions — must detect), format variance (shaped pitch vs thin story). Measurable detection rates are the acceptance evidence.
10. **Layered economy**: mechanical/deterministic checks first (cheap), semantic judgment only where mechanics can't decide — mirroring the validators+auditor pattern proven at the output side.

## Implications

Shaping proceeds to pitch MP-25. The gatekeeper completes semantic validation symmetry: input quality (gatekeeper) + output quality (auditor) — neither achievable by deterministic pipelines alone.
