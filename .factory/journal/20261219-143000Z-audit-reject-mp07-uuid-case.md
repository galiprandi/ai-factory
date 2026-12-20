---
type: audit
created_at: 2026-12-19T14:30:00Z
author: shaper
tags: [mp07, audit-reject]
related: []
supersedes: null
---

# Audit reject: MP-07 — UUID case sensitivity breaks causal matching

## Entry

Independent audit REJECTED MP-07 with one blocking violation: the projection compares raw UUID strings for chain grouping and causal matching, but the contract explicitly accepts uppercase hex characters in `id`/`correlationid`/`causationid` and the validator treats UUIDs semantically (`_same_uuid`). Adversarial probes proved: contract-valid uppercase-correlated implementation leaves pitch in `approved` instead of `implemented`; uppercase-causation audit leaves state `implemented` instead of `audit-passed`. Worse, the uppercase-keyed chain vanishes from query output without being invalid.

## Custody decision

Clear violation inside the approved pitch — the pitch requires correct derivation for contract-valid facts. No ambiguity, no reshape. Returns to Builder for correction and re-audit.

Correction direction (auditor-suggested, Shaper-endorsed): canonicalize UUID identity for projection grouping and causal comparison (uuid.UUID or canonical lowercase), preserving original envelope data for reporting.

## Non-blocking hardening note

Empty `--database ''` path exits 70 (unexpected internal failure) instead of a clean input error — operator-input handling to harden alongside.

Everything else verified acceptable: substrate hygiene, fold edge cases, disposability/determinism, real/smoke evidence, no-gos sweep, regression.
