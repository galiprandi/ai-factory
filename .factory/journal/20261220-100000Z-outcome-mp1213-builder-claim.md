---
type: outcome
created_at: 2026-12-20T10:00:00Z
author: shaper
tags: [mp12, mp13, builder-claim]
related: []
supersedes: null
---

# MP-12/13 — Builder completion claim (not acceptance)

## Entry

Builder reports the combined pitch complete: intervention contracts (9 valid/71 invalid corpus), actor catalog with echo fixture entry, persistent dispatcher (dedup, one-job serialization, completion verification, retries with backoff, escalation, resolution re-dispatch), ephemeral docker/ACP runtime with retained per-job logs, echo fixture actor image, dispatcher packaging, smoke evidence harness.

Claimed evidence: 260 offline tests OK + no-network PASS; fixture harness 9/9+71/71; end-to-end smoke evidence run `3d12aa12` PASS (48 files in `.factory/evidence/mp1213/`): real trigger→launch→completion chain, failure matrix (crash/hang/no-fact each producing 3 attempts + escalation), idempotent restart, resolution re-dispatch, strict job serialization, fail-closed startup modes. Watermarks: events exactly 4, deadletter 0 unchanged, smoke +16 itemized.

## Audit attention points flagged by Builder

1. Dispatcher ignores caused facts as new stimuli (causality guard against recursive work) — auditor must confirm this reading of "pure type→actor matching".
2. Dispatcher killed mid-job leaves `running` state unreconciled in v0 — documented stall risk.
3. Completion verification replays the topic rather than maintaining incremental projection.
4. Containerized restart-policy deployment documented and image builds, but not run as evidence (pitch allowed process-run evidence).

## Next step

Independent audit before any commit.
