---
type: decision
created_at: 2026-12-26T07:37:56Z
author: shaper
tags: [dashboard, factory-graph, observability, ux-vision]
related: [20261226-073559Z-decision-factory-graph-dashboard-vision.md]
supersedes: null
---

# Decision: layered factory graph

## Context

During dashboard shaping, the user was asked whether the n8n-like factory graph should primarily show the stable architecture, live work movement, or both.

## Decision

The desired dashboard is explicitly **both in layers**:

1. a stable architectural graph as the base layer, showing actor types and possible event flows;
2. a live activity layer on top, showing concrete work and actor activity moving through that architecture.

## Implications

The dynamic manifest must therefore support both structural topology and live causal overlays. These are related but distinct projections: topology says what can happen; causal live state says what is happening now.

## Evidence

User answer during shaping on 2026-12-26: \"La 3 definitivamente\", selecting architecture plus live activity layers.
