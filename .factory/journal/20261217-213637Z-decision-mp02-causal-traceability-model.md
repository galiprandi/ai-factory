---
type: decision
created_at: 2026-12-17T21:36:37Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 causal traceability model

## Context

The factory needs causal traceability without forcing artificial root causes onto initial events or subjects onto unrelated system events.

## Entry

Every factory event must carry extension `correlationid`. An event caused by another event must carry extension `causationid`. An event referring to a concrete work item or project must carry CloudEvents `subject`.

## Implications

Root events may omit `causationid`. Non-work-scoped events may omit `subject`. The exact semantics of these identifiers must be documented and validated through fixtures.

## Evidence

User selected `Modelo recomendado` in the second MP-02 validation round.
