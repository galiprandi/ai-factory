---
type: evidence
created_at: 2026-12-18T15:33:38Z
author: shaper
tags: [mp04, audit, cli]
related: [20261218-151509Z-evidence-mp04-builder-completion-report.md]
supersedes: null
---

# MP-04 final audit passed

## Context

The independent Auditor verified the MP-04 CLI implementation against the approved pitch, including adversarial probes beyond the Builder's own evidence.

## Entry

Independent audit verdict for MP-04: `PASS` on first audit.

Key evidence:

- All 13 appetite behaviors verified empirically; all 9 flagged Builder interpretations judged within pitch.
- The ephemeral `group.id` interpretation satisfies the pitch: the client library hard-requires the key, but no durable or coordinated group semantics exist — zero groups registered on the broker after many runs, no commits, no subscription, byte-identical re-runs, fresh UUID per invocation.
- Adversarial tail probes survived invalid UTF-8, non-JSON text, lone-surrogate escapes, scalar/array JSON, empty values, 200KB payloads, tombstones, and 2000-level deep nesting without crashing.
- Validation bypass attempts in both publish modes all failed closed with machine-readable codes and zero bytes written.
- 147 offline tests pass including networkless namespace runs; MP-02 harness unaffected.
- Broker safety: events/deadletter watermarks unchanged at 0; only permitted smoke writes occurred; topic count unchanged at 14.

## Implications

MP-04 is accepted. Manual actors can now construct, validate, publish, and inspect events traceably through the CLI using the fixture type; real domain usage unlocks with MP-05 (`pitch.approved` ingestion).

Residual non-blocking note: tail display order sorts by Kafka create-time; selection of newest N is exact for single-partition topics, but README phrasing about exact log-order is mildly imprecise for display in adversarial timestamp edge cases. Cosmetic, no action required now.

## Evidence

Independent audit report for agent `8d24faef`.
