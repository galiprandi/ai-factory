---
type: decision
created_at: 2026-12-18T16:23:54Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# MP-05 actor identity travels as suffix in the ingestion request body

## Context

The API must know which human approved the pitch. The user delegated the mechanism. Validated v1 posture: actor identity required in events, but no cryptographic identity or authentication infrastructure yet.

## Entry

The ingestion request body carries the actor suffix (for example `human.german`). The API composes the full `urn:ai-factory:actor:` URN, validates identity shape through the contract, and publishes with that actor. The API itself is the producer (`urn:ai-factory:producer:ingestion-api` or equivalent producer identity). There is no authentication in the v1 local laboratory posture.

## Implications

Identity is declared, not verified — an accepted and documented v1 limitation consistent with the validated runtime infrastructure decision. Actor identity stays attached to the content being approved rather than split across transport layers.

## Evidence

User delegation in MP-05 interrogation round 2; Shaper judgment recorded here as the binding decision.
