---
type: decision
created_at: 2026-12-26T08:05:36Z
author: shaper
tags: [mp28, reactor, bet-approved, event-driven]
related: [20261226-074558Z-decision-reactor-shaping-product-boundaries.md]
supersedes: null
---

# Decision: MP-28 event-driven Reactor approved for production intake

## Context

After the Reactor shaping round, the user instructed: advance with the pitch and send it to production. This is explicit experiment-level approval for MP-28 under the factory covenant.

## Decision

MP-28 is approved as a BET and may be submitted to the operational intake chain. The pitch boundary is the already journalized one: general deterministic event-driven automation architecture, narrow first implementation for dependency-aware work release, no dashboard/manifest/custom-rule surface in this increment.

## Implications

The Shaper may submit `.factory/pitches/mp28-event-driven-reactor.pitch.md` as an intake submission targeting `galiprandi/ai-factory` on `main`. Builder output remains a claim requiring independent audit; merger escalation or rejection follows ordinary factory rules.

## Evidence

User instruction on 2026-12-26: "Avanza con el pitch y mandalo a producción".
