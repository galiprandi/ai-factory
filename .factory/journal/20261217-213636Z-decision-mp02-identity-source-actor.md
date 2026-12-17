---
type: decision
created_at: 2026-12-17T21:36:36Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 requires producer source and accountable actor identity

## Context

A technical producer such as an API or CLI may publish an event on behalf of a human or agent. Treating those identities as identical would weaken accountability and future auditability.

## Entry

Every factory event must carry both:

- CloudEvents `source`, identifying the technical producing component;
- extension `actor`, identifying the accountable semantic actor.

## Implications

MP-02 must validate presence and format constraints for both identities. Cryptographic identity remains outside v1.

## Evidence

User selected `source + actor` in the second MP-02 validation round.
