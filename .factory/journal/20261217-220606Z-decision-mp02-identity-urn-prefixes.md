---
type: decision
created_at: 2026-12-17T22:06:06Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 uses strict URN prefixes for source and actor

## Context

Identity must be validatable without prematurely building a closed actor catalog. Unstructured strings would make typos indistinguishable from valid new identities.

## Entry

CloudEvents `source` must use the prefix `urn:ai-factory:producer:` and extension `actor` must use the prefix `urn:ai-factory:actor:`. A closed identity catalog remains outside MP-02.

## Implications

MP-02 can validate identity shape without deciding the future actor catalog schema or enrollment mechanics.

## Evidence

User selected `URN estricto` in the final MP-02 contract-detail round.
