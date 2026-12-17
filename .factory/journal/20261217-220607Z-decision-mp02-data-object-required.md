---
type: decision
created_at: 2026-12-17T22:06:07Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 requires JSON object data

## Context

CloudEvents makes `data` optional, but the factory requires every event type to have a versioned payload schema and semantic self-containment.

## Entry

Every factory event must include `data`, and `data` must be a JSON object. Event types without additional payload content may use an empty object `{}`.

## Implications

MP-02 fixtures must reject missing `data` and non-object `data`. Payload schemas define the exact object shape for each fixture event type.

## Evidence

User selected `Exigir objeto` in the final MP-02 contract-detail round.
