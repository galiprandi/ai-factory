# Decision: MP-24 BET approved with pass-through amendment — ADR-001 born

## Entry

User approved the MP-24 pitch as BET with one amendment that elevates to architectural principle: enriched completion facts must carry exactly what the ACP protocol returns, verbatim, without validation or normalization — it is metadata, and if the protocol evolves the factory must not require changes. Normalization is the consumer's responsibility. User explicitly requested this be recorded as an ADR.

## Consequences

- ADR-001 created (`ADR.md`): pass-through metadata — the factory transports, consumers interpret. The ADR moratorium is lifted selectively for durable cross-cutting principles, by explicit user decision; `AGENTS.md` Layer 1 status updated accordingly.
- MP-24 pitch amended: emission path is verbatim pass-through or the bet fails; derived views (tool counts, behavioral aggregates) are consumer-side only (projection, SDK, MP-23 distiller). Dialect variance becomes consumer concern by design. Metadata/content boundary declared: protocol metadata passes, content streams never enter events.
- Shaping of the next milestone proceeds during MP-24 construction time, per user direction.

## Evidence

User message 2026-12-24: "debemos guardar exactamente lo que devuelve el protocolo acp sin validar (es metadata) para que si evoluciona no debamos tocar la fábrica. siempre en raw, la normalización es responsabilidad del consumer. recordad con adr. Con ese cambio apruebo el bet."
