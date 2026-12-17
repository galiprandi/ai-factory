---
type: decision
created_at: 2026-12-17T21:36:35Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 event type naming convention

## Context

Event types must carry semantic meaning because the factory uses one primary Kafka topic rather than encoding event types in topic names. A consistent naming convention is required before schemas can exist.

## Entry

Factory event types will use the convention `ai_factory.<domain>.<fact>.v<major>`, for example `ai_factory.pitch.approved.v1`.

## Implications

Event type names are versioned and use dot-separated lowercase semantic segments. The convention does not pretend ownership of an external DNS domain.

## Evidence

User selected `ai_factory dots` in the second MP-02 validation round.
