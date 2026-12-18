---
type: evidence
created_at: 2026-12-18T17:32:52Z
author: shaper
tags: [mp05, audit, validation, cloudevents]
related: []
supersedes: null
---

# MP-05 audit rejected: garbage-input 500s and README inaccuracy

## Context

The independent Auditor verified most MP-05 evidence — contract, smoke happy path, first real write byte-exactness, no-gos, offline suite, zero-write negative matrix across 85+ adversarial cases — but rejected acceptance on three concrete defects.

## Entry

Audit verdict for MP-05: `REJECT` with three violations:

1. Invalid/garbage `Content-Length` values (Unicode digits passing `str.isdigit()`, digit strings exceeding Python's integer conversion limit) produce HTTP 500 `internal-error` instead of 4xx machine-readable validation failures. Clear violation inside the approved pitch, which requires garbage input to fail closed with 4xx codes.
2. Unpaired surrogates in payload strings pass validation but crash serialization with raw `UnicodeEncodeError`, surfacing as HTTP 500 — the same incoherence class as the MP-03 `subject` ambiguity: an event that passes validation must be serializable and publishable.
3. README documents `content-length-invalid` as 411 while implementation correctly uses 400 for malformed values (411 only for missing/duplicate) — documentation inaccuracy.

## Implications

Items 1 and 3 are clear violations: Builder corrects and re-audit, no reshape. Item 2 requires the Shaper clarification recorded in the companion decision entry.

## Evidence

Independent audit report for agent `ff8ecd50`.
