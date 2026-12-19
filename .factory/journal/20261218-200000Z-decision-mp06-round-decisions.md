---
type: decision
created_at: 2026-12-18T20:00:00Z
author: shaper
tags: [mp06, walking-skeleton, manual-actors]
related: []
supersedes: null
---

# MP-06 round decisions: cycle, event types, payloads, evidence

## Context

MP-06 (manual-actor walking skeleton) shaping interrogation, rounds 1-2.

## Entry

User decisions:

1. The skeleton walks the minimal Shape Up cycle end to end: human ingests approved pitch → human acts as Builder emitting facts → human acts as Auditor emitting facts. Validates full traceability without automation.
2. Actor work facts use real domain event contracts v1 — not a generic type.
3. Minimal event set: two types — `implementation.completed` (already validated conceptually) and `audit.completed` carrying verdict pass/reject in payload. No work-claim event; work is self-assigned in v1.
4. Payloads carry outcome plus immutable references: implementation.completed = outcome claim + commit/branch reference + summary; audit.completed = verdict + findings + reference to the audited fact (via causal chain). No large embedded artifacts.
5. MP-06 includes the CLI ingestion command (deferred from MP-05) plus a documented reproducible manual runbook executed as real evidence.
6. Delegated to Shaper: which pitch the evidence walks through the cycle.

## Implications

Contract expansion (two new operational types), CLI ingest, and the runbook are one coupled pitch. The walkthrough writes real domain events to the primary log, so the evidence subject must be real work, small and useful.
