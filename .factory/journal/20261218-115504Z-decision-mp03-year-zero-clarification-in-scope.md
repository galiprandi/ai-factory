---
type: decision
created_at: 2026-12-18T11:55:04Z
author: shaper
tags: [mp03, sdk, approval]
related: []
supersedes: null
---

# MP-03 includes year-zero contract documentation clarification

## Context

The final alignment round asked whether documenting the year-`0000` rejection in `contracts/events/README.md` plus a negative fixture should be part of MP-03 scope. The user delegated the decision to Shaper judgment.

## Entry

MP-03 scope includes the year-zero contract documentation clarification and one negative fixture. Rationale: the decision was already made and journalized; leaving the contract undocumented would preserve a known ambiguity in the canonical artifacts. The harness already rejects year `0000`, so this aligns documentation with behavior rather than changing validated semantics.

## Implications

The MP-02 fixture harness gains one negative fixture and its README states the factory time profile explicitly. This is a clarification, not a contract version mutation.

## Evidence

User delegation in MP-03 final alignment round; Shaper recommendation accepted by delegation.
