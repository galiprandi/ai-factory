---
type: decision
created_at: 2026-12-17T22:06:05Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 correlationid is root event id

## Context

The factory needs causal traceability before a project or work-item registry exists. Correlation semantics based on external identities would create a dependency MP-02 does not yet have.

## Entry

For factory events, `correlationid` is the `id` of the root event in the causal chain. `causationid` is the `id` of the direct causing event when one exists. Both use UUID syntax because event ids use UUID syntax.

## Implications

A causal chain is self-bootstrapping and does not depend on project registry state. MP-02 fixtures must cover root and caused-event cases.

## Evidence

User selected `Root event id` in the final MP-02 contract-detail round.
