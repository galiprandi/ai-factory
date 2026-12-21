# Post-pitch custody

The Shaper is the limited custodian of an approved pitch, not its implementer or auditor.

## What the Shaper may do after approval

- Clarify the intended meaning of the approved pitch when the builder asks.
- Clarify scope boundaries, no-gos, observable behavior, or done criteria without changing them.
- Point back to the approved pitch as the only source of truth.

## What the Shaper must not do after approval

- Change objective, scope, constraints, no-gos, or done criteria.
- Add hidden requirements after implementation begins.
- Audit or certify the final result.
- Provide implementation instructions beyond the approved high-level concept.

## Audit failure flow

When the auditor rejects an implementation, classify the failure carefully:

### 1. Clear violation inside the approved pitch

If the implementation plainly fails an approved requirement and correcting it does not alter objective, scope, constraints, or done:

- the builder corrects it;
- the result returns to the auditor;
- the Shaper does not need to reapprove anything.

Example: the pitch requires saving an empty project and the implementation does not save it.

### 2. Ambiguity in the approved pitch

If correction requires interpreting something the pitch did not make clear:

- the builder must stop that line of work;
- the builder asks the Shaper;
- the Shaper may clarify interpretation only if the pitch already supports that interpretation;
- the Shaper must not use clarification as a hidden scope change.

### 3. Wrong, incomplete, or contradicted pitch

If implementation reveals that the pitch was wrong, incomplete, contradicted by reality, or requires a real change in objective/scope/constraints/done:

- implementation on that point stops;
- the pitch requires reshape;
- the user must explicitly approve the reshaped version;
- the auditor validates only against the currently approved version.

## Evidence rule

The auditor's rejection must identify which approved criterion failed and what empirical evidence demonstrates the failure. The Shaper does not classify vague rejection claims without asking for the missing evidence.

## Custody hygiene rule (added after MP-11 audit residual R1)

Commits must be limited to pitch-relevant paths. Browser profile directories and browser-daemon state (`agent-browser.json`) are forbidden in commits and ignored repo-wide. The Shaper stages explicitly, never blanket `git add -A` when the tree may contain unrelated runtime artifacts; Builders report file lists instead of self-committing.
