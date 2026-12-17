---
type: decision
created_at: 2026-12-17T15:40:03Z
author: shaper
tags: [events, payload, traceability]
related: []
supersedes: null
---

# Events are semantically self-contained but not operationally isolated

## Context

The user initially required every event to be self-contained. Literal operational isolation is impossible because Builders and Auditors must access repositories, tests, dependencies and credentials.

## Entry

An event is semantically self-contained and causally independent: it contains enough meaning, constraints, identifiers and references for an actor to understand and execute the work without relying on prior conversation or replaying earlier events.

The event may still reference immutable external artifacts such as repositories or commits, and actors may use authorized tools, repositories and credentials.

Semantic content should be embedded. Large artifacts or repositories should be referenced through immutable references where practical.

The pitch itself is initially stored only inside the event; Kafka is the initial historical record.

## Implications

Event payloads must be designed around meaning and reproducibility, not arbitrary size minimization nor impossible operational isolation.

## Evidence

User approved semantic embedding and the refined definition after examples for Builder, Auditor and Merger.
