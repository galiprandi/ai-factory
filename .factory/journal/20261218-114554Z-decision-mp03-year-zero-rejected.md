---
type: decision
created_at: 2026-12-18T11:45:54Z
author: shaper
tags: [mp03, sdk, events]
related: []
supersedes: null
---

# Factory time profile rejects RFC3339 year 0000

## Context

MP-02 audit surfaced an ambiguity: RFC3339 year-zero interpretation is contested across specifications and validator ecosystems, and Python `datetime` does not support years before 1. MP-03 reusable validation must not inherit this accidentally.

## Entry

The factory time profile explicitly rejects year `0000`. Valid factory timestamps use years `0001` through `9999` in canonical UTC `Z` form. This is a deliberate factory profile narrowing, documented as such, not an accident of the Python implementation.

## Implications

Contract documentation and MP-03 validation must state and enforce this rule explicitly. It is sufficient for all operational factory events and keeps validation deterministic.

## Evidence

User answer in MP-03 interrogation round 1, resolving open question `20261218-001948Z-open_question-mp02-rfc3339-year-zero.md`.
