# Decision: MP-24 shaping round — operational observability surface

## Context

User selected supervision (originally MP-08, deferred until the factory runs unattended — now true). Shaping conversation revealed the user's long-term vision differs from the original Progress Supervisor concept: not an intelligent watchdog actor, but observability infrastructure — the substrate any future supervision would consume.

## Validated decisions

1. **Vision**: control-panel substrate. Real-time high-level operation view fed by the event bus; retrospective windows for failure forensics; drill-down into completed work. Explicitly NOT live agent-internals observation. Delivery: SDK + CLI as the real product; a future UI consumes the SDK, never the bus directly.
2. **Emergent topology**: actors connect/disconnect constantly and flows are configurable (Shaper becomes a factory actor in v2; actors will exist before and after the current chain). Therefore the surface must NOT hardcode a pipeline diagram: actors/roles appear in the view only when bus evidence within the query window shows them operating. Topology is derived data, not configuration.
3. **Inline behavioral metadata**: completion facts carry a compact ACP-derived summary (tokens, cost-if-present, duration, iterations, tool inventory counts) embedded in the event itself — the runtime already holds this data at emission time, so capture cost is zero. Aggregates only; raw streams never enter events. Rationale: high-level forensic analysis directly from event history. User: "no creo que haga la diferencia pero estaría bueno tenerlo y es gratis."
4. **Single BET**: event enrichment + projection + SDK + CLI in one bet — the surface demonstrates better with enriched events and enrichment is small.
5. **Retention independence**: broker retention is configurable and a deployer decision (10d may suffice for some, others need more or separate persistence). Consequence: the projection persists its own state as it consumes — available history becomes "everything since this deployment started projecting," independent of broker retention.
6. **Two CLI modes only**: live (in-flight now) and date-range query. No watch/snapshot proliferation.
7. **No supervisor intelligence in this MP**: no alerting, no escalation, no anomaly detection — pure observability substrate. The watchdog/drift/economics supervision discussion is documented as future candidates that would consume this substrate.

## Implications

Shaping proceeds to pitch MP-24 with both layers in one bet. The distinction observability-vs-supervision is journalized so the deferred supervisor-actor question remains open for a future evidence-informed round.

## Evidence

User conversation 2026-12-24 — vision narrative, answers to the three open shaping questions.
