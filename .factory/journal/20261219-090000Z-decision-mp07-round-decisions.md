---
type: decision
created_at: 2026-12-19T09:00:00Z
author: shaper
tags: [mp07, projection, consumption]
related: []
supersedes: null
---

# MP-07 round decisions: purpose, consumption substrate, storage, query

## Context

MP-07 (minimal work projection) shaping interrogation.

## Entry

User decisions:

1. The projection answers state per work item: for each correlation chain, where the work stands (approved → implemented → audited pass/reject).
2. Reusable consumption is born in MP-07: the SDK gains a consumption substrate and the projection builds on it. Future actors will reuse it.
3. Delegated to Shaper: storage/update model — decided SQLite (stdlib) full rebuild from the log, faithful to the validated disposable/rebuildable rule; no consumer-group offset state.
4. Delegated to Shaper: query surface — decided CLI command, consistent with manual tooling; no new service surface.

Shaper scoping decisions within the delegation:

- The consumption substrate scope is read/replay primitives: deserialization, validation-on-read, iteration from the beginning of a topic. Subscription/consumer-group management for actors is NOT in MP-07 scope — it belongs to the dispatcher/actor pitches.
- Invalid messages encountered during projection are surfaced explicitly, never silently dropped.
- Deadletter projection is out of scope.
