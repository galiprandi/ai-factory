---
type: decision
created_at: 2026-12-17T22:06:08Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 dataschema omits the ai_factory type prefix

## Context

`type` and `dataschema` must be consistent without simply duplicating the entire event type inside the schema URI.

## Entry

For event type `ai_factory.<domain>.<fact>.v<major>`, the corresponding `dataschema` must be `urn:ai-factory:schema:<domain>.<fact>.v<major>`. Validation must reject mismatches.

## Implications

MP-02 must define and test exact type/schema consistency rules through fixtures.

## Evidence

User selected `Sin prefijo` in the final MP-02 contract-detail round.
