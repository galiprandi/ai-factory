---
type: decision
created_at: 2026-12-17T15:40:01Z
author: shaper
tags: [kafka, cloudevents, architecture]
related: []
supersedes: null
---

# Kafka plus CloudEvents is a non-negotiable backbone

## Context

The event bus could have been treated as either a core architectural commitment or premature infrastructure. The user clarified that validating event-driven orchestration is the point of the factory.

## Entry

Kafka plus CloudEvents is mandatory. Without the event bus, there is no factory.

Events must use CloudEvents as the envelope. Event types and payload schemas must be versioned and validated before publication. During v1, schemas may be maintained strictly inside the factory repository rather than through an external schema registry.

## Implications

No walking skeleton that bypasses the bus can count as factory validation. Manual actors must also participate through events.

## Evidence

Explicit user answer: without the event bus there is no factory; Kafka plus CloudEvents was selected directly.
