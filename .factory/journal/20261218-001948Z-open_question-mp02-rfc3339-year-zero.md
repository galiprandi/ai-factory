---
type: open_question
created_at: 2026-12-18T00:19:48Z
author: shaper
tags: [mp02, audit, events, cloudevents]
related: [20261217-234900Z-evidence-mp02-final-audit-pass.md]
supersedes: null
---

# RFC3339 year-zero semantics remain unspecified

## Context

During re-audit, copied-tree probes showed the MP-02 harness rejects RFC3339-like timestamps with year `0000` because Python `datetime.date` has minimum year 1. RFC3339 text around year zero is contested across Gregorian/ISO interpretations and validator ecosystems. The approved MP-02 pitch did not explicitly decide this edge case.

## Entry

Should the factory event contract accept or reject year `0000` in `time` values? This is currently unspecified.

## Why it matters

MP-02 validation is fixture-only and contemporary factory events make the edge case practically irrelevant. However, MP-03 or a later runtime validation layer must not accidentally treat this harness behavior as a deliberate contract decision unless the Shaper and user make it explicit.

## Current status

Deferred. It did not block MP-02 acceptance because it was outside explicit approved criteria, was not observed in realistic fixtures, and the MP-02 harness is not a reusable runtime validation layer.
