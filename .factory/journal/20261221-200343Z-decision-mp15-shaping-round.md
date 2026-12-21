# Decisions: MP-15 shaping round (user answers)

1. **Reject loop: retry with feedback** — an audit reject re-dispatches the Builder with the findings as correction context, bounded, escalating to humans when exhausted. Consistent with the validated escalation hierarchy.
2. **The Auditor may execute code inside its container** as part of forming its semantic judgment — sandboxed, ephemeral, credential-free. This is evidence-for-judgment, not deterministic validation on the bus; the separation validated on 2026-12-17 stands.

Shaper-decided within delegation: same harness lineage as the Builder (Devin CLI, swe-2-1-medium); verdict reaches the runtime through a structured output artifact validated before emission — no new MCP surface in v1; correction cycles push additional commits to the same branch/PR (single review thread); correction budget bounded and documented in the pitch.
