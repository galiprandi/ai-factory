# ADR — Architecture Decision Records

Durable architectural principles of the ai-factory. The experimental journal (`.factory/journal/`) remains the continuous memory; ADRs record only cross-cutting principles expected to outlive individual milestones. The moratorium on ADRs during the early experimental phase is lifted selectively for principles of this class, by explicit user decision.

## ADR-001: Pass-through metadata — the factory transports, consumers interpret

**Status**: accepted (2026-12-24, explicit user decision during MP-24 shaping)

**Context**: Actor completion facts need to carry ACP session metadata for observability and forensics. The alternative considered was a compact normalized summary (selected fields, derived aggregates like tool counts and iteration structure) computed by the factory at emission time.

**Decision**: The factory embeds protocol-returned metadata **verbatim** — unvalidated, unnormalized, unfiltered — in event payloads. The factory never interprets metadata. Normalization, derivation, aggregation, and dialect reconciliation are exclusively the responsibility of consumers (projections, SDKs, distillers, UIs).

**Consequences**:

- ACP protocol evolution requires zero factory changes; new fields flow through automatically.
- Harness dialect variance (MP-22 evidence: devin/agy/opencode/pi-acp all differ) is a consumer concern by construction, not a factory defect to normalize away.
- The factory cannot accidentally lose information through premature schema selection — the log carries everything the protocol reported.
- Consumers bear the complexity of heterogeneous raw shapes; derived views must be honest about dialect coverage rather than forced-uniform.
- The boundary is metadata versus content: protocol-level metadata passes through; content streams (reasoning text, tool payloads, transcripts) never enter events, for size and public-repository hygiene.
