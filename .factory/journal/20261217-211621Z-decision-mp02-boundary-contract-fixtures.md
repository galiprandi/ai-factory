---
type: decision
created_at: 2026-12-17T21:16:21Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 boundary is contract plus fixture validation

## Context

MP-02 could have become only documentation, a reusable validation library, or the event SDK itself. Each option either lacked empirical capability or expanded scope into MP-03.

## Entry

MP-02 will deliver versioned event contracts, conventions, examples, and executable validation of local fixtures. It will not implement the SDK, publish to Kafka, consume Kafka, provide a CLI, or provide an API. MP-03 will use these contracts for reusable Kafka event operations.

## Implications

MP-02 proves that the contract can accept valid events and reject invalid events locally without contaminating the event backbone or expanding into transport infrastructure.

## Evidence

User selected `Contrato + fixtures` in the first MP-02 validation round.
