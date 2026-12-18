---
type: decision
created_at: 2026-12-18T11:48:49Z
author: shaper
tags: [mp03, sdk, events, kafka]
related: []
supersedes: null
---

# MP-03 schema source: contracts/ artifacts loaded at runtime

## Context

The SDK must validate against the canonical contract artifacts. Embedding copies risks drift; code generation adds pipeline complexity beyond the MP-03 appetite.

## Entry

The SDK loads schemas and the event-type registry from the `contracts/events/` artifacts at runtime, through a configurable path defaulting to the repository copy. `contracts/events/` remains the single source of truth.

## Implications

No duplicated schema copies may be introduced. Any contract change automatically affects SDK validation when the same artifacts are used.

## Evidence

User delegated this decision to Shaper judgment in MP-03 interrogation round 2.
