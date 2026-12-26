---
type: decision
created_at: 2026-12-26T07:35:59Z
author: shaper
tags: [dashboard, observability, actor-lifecycle, factory-graph, ux-vision]
related: [20261226-072806Z-decision-event-driven-reactor-vision.md, 20261226-073101Z-decision-actor-instance-lifecycle-visibility.md]
supersedes: null
---

# Decision: factory graph dashboard vision

## Context

The user clarified the desired observability experience for actors and the future dynamic factory manifest. The goal is not deep real-time introspection inside each actor. The primary experience is a visual factory overview.

## Decision

1. **Factory graph as the primary mental model**: the dashboard should represent the factory as a graph, conceptually similar to n8n, where actors are nodes and event flows are edges.
2. **Activity as visible lights**: actor nodes should show live activity state through simple visual indicators that turn on and off as actor instances start and finish.
3. **Click for detail**: selecting an actor or activity indicator should reveal details such as usage, execution identity, timestamps, terminal state, and related work linkage.
4. **Hover for lightweight context**: hovering over nodes or edges should expose concise contextual information without navigating away.
5. **No inside-the-actor live tracing requirement**: the dashboard does not need to expose the actor's internal reasoning or step-by-step real-time behavior. Boundary lifecycle, activity, cost/usage, and outcome visibility are sufficient for the initial product vision.
6. **Graph derives from the dynamic manifest**: the future actor registry/manifest should provide the structural graph; lifecycle events provide activity state; usage and outcome facts provide detail.

## Implications

The dynamic actor manifest is not only validation infrastructure. It is also the structural source for a visual operations interface. This strengthens the case for separating actor type capabilities from concrete instance lifecycle events.

## Evidence

User shaping clarification on 2026-12-26: the desired experience is literal activity lights on a factory graph, clickable actor details including usage, hover context, and no requirement for real-time visibility into the actor's internal operation.
