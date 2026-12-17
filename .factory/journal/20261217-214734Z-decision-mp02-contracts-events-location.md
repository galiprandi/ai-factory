---
type: decision
created_at: 2026-12-17T21:47:34Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 event contracts live under contracts/events

## Context

Event contracts are operational artifacts shared by future SDK, API, CLI, and actors. They are distinct from the experimental memory stored in `.factory/journal`.

## Entry

MP-02 event contracts, schemas, registry metadata, fixtures, and contract documentation will live under `contracts/events/`.

## Implications

The location becomes part of the public repository contract. Internal file layout beneath that directory may remain a builder detail unless the pitch specifies observable examples.

## Evidence

User selected `contracts/events` in the third MP-02 validation round.
