# Learning: harness evaluation must separate mechanism from model-dependent semantics

## Context

After the MP-26 closure, the user correctly challenged two residual-risk framings that attributed builder quality and gatekeeper uncertainty behavior too directly to goose as a harness.

## Entry

When the harness faithfully preserves the factory prompt, repository context, tool surface, and artifact channel, semantic outcomes are primarily properties of the combined **model + prompt + context** system, not of the harness alone. This applies especially to:

1. builder implementation quality on non-trivial work;
2. gatekeeper uncertainty versus decisive judgment posture.

The harness still matters for operational mechanics and behavioral shaping surface: ACP correctness, session stability, MCP wiring, tool exposure, artifact completion, context loss, permission behavior, usage reporting, timeout/cancel behavior, retries, and whether the model's chosen actions are executed faithfully. Therefore future harness comparisons should not treat a single semantic outcome as a harness-quality ranking unless model, prompt, corpus, and context are held constant and repetitions are sufficient.

## Implications

- MP-26 proves goose's mechanical/protocol fitness and basic operational competence with the selected deployment model; it does not isolate goose as the cause of good or bad semantic judgment.
- Future evaluation of semantic quality should be framed as evaluation of a deployable harness+model configuration.
- Harness-only comparison should emphasize protocol reliability, integration friction, resource footprint, auth portability, observability, and failure behavior.
- Model comparisons can reuse the same harness as a control when the harness does not alter prompts or context differently across models.

## Evidence

User correction after MP-26 closure: builder quality and gatekeeper uncertainty depend more on the model than on the harness. This entry preserves the distinction without rewriting MP-26 evidence or audit results.
