---
type: outcome
created_at: 2026-12-19T14:00:00Z
author: shaper
tags: [mp07, builder-claim]
related: []
supersedes: null
---

# MP-07 — Builder completion claim (not acceptance)

## Entry

Builder reports MP-07 complete: SDK consumption substrate (`consumption.py`, manual assignment only, no groups/commits), work projection (`work_projection.py`, closed state set, causal fold, SQLite full rebuild), CLI `query` command, README docs. No new dependencies, tail untouched.

Claimed evidence: 240 offline tests OK (20 new), no-network PASS including bubblewrap native isolation; real-log projection shows exactly MP-05 `approved` + walkthrough `audit-passed`; 15 controlled smoke writes prove every state including blocked and correction-loop supersession; malformed raw messages surfaced without crash; disposability/determinism proven by identical content hashes; events watermark exactly 4 / deadletter 0 unchanged throughout.

Audit attention points claimed: single-partition ordering assumption documented; invalid correlated messages counted but never mutate state; ephemeral group.id required by client config but no durable position used.

## Next step

Independent audit.
