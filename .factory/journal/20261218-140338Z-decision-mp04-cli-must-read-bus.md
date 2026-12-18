---
type: decision
created_at: 2026-12-18T14:03:38Z
author: shaper
tags: [mp04, cli, events]
related: []
supersedes: null
---

# MP-04 CLI includes reading the bus

## Context

Manual actors need to observe the event trace to act on it. The SDK deliberately has no consumer API because MP-03 deferred consumption. The user decided the CLI must also read the bus.

## Entry

MP-04 scope includes read/inspect capability for the event bus. The exact implementation level (CLI-local display tooling versus reusable SDK consumption capability) is a round-2 shaping question, but the capability itself is decided.

## Implications

MP-04 is larger than write-only tooling. Consumer-group semantics, offset management, and actor-facing subscription APIs remain out of scope regardless of the implementation level chosen.

## Evidence

User answer in MP-04 interrogation round 1.
