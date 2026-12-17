---
type: decision
created_at: 2026-12-17T22:03:21Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 uses JSON Schema Draft 2020-12

## Context

JSON Schema behavior differs across dialects. A precise dialect is necessary for deterministic validation across current and future implementations.

## Entry

MP-02 payload schemas and contract validation fixtures will use JSON Schema Draft 2020-12.

## Implications

Future SDK/API implementations must use validator behavior compatible with Draft 2020-12 unless a later reshaped decision changes the dialect.

## Evidence

User selected `2020-12` in the final MP-02 validation round.
