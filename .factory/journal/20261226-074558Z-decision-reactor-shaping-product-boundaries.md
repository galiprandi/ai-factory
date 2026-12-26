---
type: decision
created_at: 2026-12-26T07:45:58Z
author: shaper
tags: [reactor, dependencies, dashboard, architecture-validation, product-boundaries]
related: [20261226-072806Z-decision-event-driven-reactor-vision.md, 20261226-073756Z-decision-layered-factory-graph.md]
supersedes: null
---

# Decision: Reactor shaping product boundaries

## Context

The user answered the remaining product-level shaping questions for the event-driven Reactor, dependency handling, dashboard evolution, and broken-path behavior. Where the user delegated judgment, the Shaper selected conservative initial boundaries.

## Decisions

1. **Dependency declaration starts with real IDs**: the first version uses IDs returned by prior work registration. Batch aliases remain a possible future convenience, but are not initial scope because batch atomicity, validation, and rollback semantics add disproportionate complexity before evidence of need.
2. **Reactor is designed as a general automation engine from the start**: the user approved the ambitious framing if it does not create excessive additional work. The boundary is therefore architectural generality with narrow implementation: rules and actions are general abstractions, while the first implemented action is limited to releasing work into intake.
3. **Dashboard evolves in phases**: first observation of the stable architecture plus live activity layer; later the same interface may become a controlled design/configuration surface.
4. **Broken paths produce visible invalid/degraded architecture states**: the system should warn and mark broken topology clearly, but not necessarily prevent operation in the experimental factory. Hard activation blocking can become policy later if evidence justifies it.

## Shaper interpretation

The approved ambition does not mean implementing every automation feature immediately. It means avoiding a one-off dependency valve whose concepts would have to be discarded. The first implementation should validate the general model through the dependency use case.

## Implications

The eventual pitch can frame the Reactor as general event-driven control-plane infrastructure while keeping its initial behavioral surface small. Dashboard design/controls and topology enforcement are separate future increments.

## Evidence

User answers during shaping on 2026-12-26: dependency declaration delegated to Shaper judgment; Reactor ambition approved conditional on reasonable cost; dashboard should first observe and later design; broken paths should warn or mark invalid without a firm preference for hard blocking.
