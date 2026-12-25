# Decision: MP-26 BET approved — goose-acp default harness validation

## Context

After comparative harness analysis, the user approved the MP-26 pitch as BET with three explicit shaping decisions that amend the original strict-gate draft. MP-26 evaluates goose-acp as the default ACP harness for builder, auditor, merger, and intake gatekeeper, with migration conditional on real evidence rather than preference.

## Validated decisions

1. **Lifecycle judgment exception**: merge completion remains the ordinary acceptance gate, but if the lifecycle chain stops earlier, the Builder must preserve honest evidence, identify the terminal stage, and escalate the migration decision to the user. Incomplete lifecycle evidence does not automatically authorize migration, but the user may explicitly authorize it after reviewing the evidence.
2. **Container boundary accepted**: strict harness-level read-only permissions are not a gate in this MP. The ephemeral container remains the principal isolation boundary.
3. **Provider-agnostic documentation boundary**: public documentation and the ADR must describe portable provider configuration only. No specific local gateway or provider arrangement becomes a canonical dependency or adoption rationale.
4. **Uniform initial model**: builder, auditor, merger, and gatekeeper all use the same deploy-selected model in this MP; no per-role model matrix.
5. **Non-overridable gates remain strict**: no migration if usage accounting is unavailable, mediator MCP fails, secret/redaction safety fails, runtime core gains harness-specific branching, or validation evidence is coerced.

## Implications

Implementation may proceed under the approved pitch. The default catalog flip, README update, and ADR are conditional implementation outcomes, not pre-decided conclusions. A failed or partial validation is still valuable experimental evidence and must be preserved honestly.

## Evidence

Explicit user approval in the shaping conversation after reviewing the pitch and answering the final alignment questions. Approved artifact: `.factory/pitches/mp26-goose-default-harness.pitch.md`.
