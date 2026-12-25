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

## ADR-002: Default ACP harness is deploy-time goose plus operator-selected provider configuration

**Status**: accepted (2026-12-25, conditional MP-26 implementation outcome after the approved lifecycle gates passed)

**Context**: The factory's runtime thesis is harness agnosticism: initialize/session/prompt, mediated MCP, permission handling, and usage capture must remain generic runtime machinery while harness selection lives in images, catalogs, and deployment configuration. The prior operational default proved the lifecycle but was a proprietary harness. MP-22 showed that alternative harnesses could be introduced without runtime-core branching; MP-26 then required real evidence before migration rather than adoption by preference.

**Decision**: Use pinned, hash-verified goose-acp as the operational default ACP harness for builder, auditor, merger, and intake gatekeeper. All four roles initially use one deploy-selected model. Provider endpoint, provider authentication, and model selection remain operator deployment material mounted read-only through generic catalog auth/config locations. The factory does not require or canonically endorse any specific provider, gateway, or local network arrangement. The pre-migration proprietary-harness catalog and image assets remain available as fallback/control evidence.

**Consequences**:

- Runtime core remains harness-agnostic; changing or reverting the operational harness is a catalog/image deployment decision, not a runtime-code branch.
- MP-26 evidence required populated `PromptResponse.usage`, successful mediated MCP invocation, honest gatekeeper corpus behavior, and a complete intake → build → audit → merge lifecycle before the default flip.
- The container remains the principal isolation boundary. Goose's weaker harness-native role-permission granularity is an accepted tradeoff of this decision, not a hidden invariant.
- Operators must supply compatible provider configuration and transient credential material outside the repository. No credential or provider secret is part of the image, catalog, events, evidence, or public documentation.
- Token and cost dialects remain protocol-reported evidence rather than cross-harness commensurate units; zero or absent native cost is a coverage limitation, never proof of free operation.
