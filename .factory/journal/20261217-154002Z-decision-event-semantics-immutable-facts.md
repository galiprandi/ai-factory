---
type: decision
created_at: 2026-12-17T15:40:02Z
author: shaper
tags: [events, semantics, immutability]
related: []
supersedes: null
---

# Events are immutable domain facts, not commands

## Context

The system needs to remain agnostic to workflows and actors. Naming commands or actors inside events would couple the architecture to a particular flow.

## Entry

Events must represent domain facts in past tense, such as `pitch.approved`, not commands such as `builder.run`. They must not name the actor expected to react.

Events are immutable. Agents must never modify published events. Corrections, compensations or changed decisions must be represented as new events.

In the first factory flow, the initial event is `pitch.approved`, published only after explicit user approval.

## Implications

Workflow emerges from actor subscriptions, capabilities and policies rather than from hardcoded instructions embedded in event names.

## Evidence

User approved domain-fact semantics after the trade-off was explained and later confirmed immutability.
