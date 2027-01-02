---
type: evidence
created_at: 2027-01-02T08:45:00Z
author: builder
tags: [cli, projection, performance, dogfooding]
related: [2027-01-01-unified-operator-cli.md, 2027-01-01-cli-dogfooding-correction.md]
supersedes: null
---

# Question-driven operator surface over persistent incremental projection

## Context

Approved pitch (2027-01-02): the CLI must answer the four real operator
questions — "¿Estado?", "¿Qué está produciendo la fábrica?", "¿El trabajo X ya
está?", "¿Está trabada?" — each with one simple command, correct against bus
facts, on top of a persistent incremental projection that checkpoints its bus
offset instead of re-reading the whole log per query.

## Entry

Implemented exactly that, in the projection layer and CLI/SDK surface only:

1. **Persistent incremental projection** (`ai_factory_events.operational`):
   per-partition offset checkpoints in the SQLite `meta` table; steady-state
   catch-up requests only new offsets from the consumption substrate
   (`replay_events(start_offsets=…)`) and inserts only new facts. Checkpoint
   continuity is verified byte-for-byte against stored facts at the first
   replayed offset of each partition's delta window; any divergence, schema
   drift, or missing checkpoint triggers an honest rebuild from retained bus
   truth, reported in the returned `ProjectionStatus` (`rebuilt`,
   `rebuild_reason`) — never silent trust. Retention marking is driven by the
   observed broker low watermark (`observe_window`), so facts aged out of the
   broker are honestly beyond-retention history even when a delta pass yields
   zero messages.

2. **Dashboard-shaped SDK documents**: `factory_status`, `production_status`,
   `resolve_work_handle`, `stall_report` return documents with the stable
   section keys `exceptions` / `in_flight` / `recent_completed` /
   `actor_health`, versioned (`board_schema_version: 1`) inside the existing
   CLI envelope. The CLI is a thin adapter; no presentation logic in the SDK.

3. **Handle resolution**: `factory work status <handle>` accepts correlation
   id prefix, PR number, or title fragment. Ambiguity raises an instructional
   usage error whose envelope carries the candidate list — never a guess.

## Evidence — dogfooding against the real production bus (2027-01-02, host reboot recovery window)

Broker reachability note: the production Redpanda advertises `lenovo.local`,
unresolvable inside this sandbox; evidence was collected through a dev-loop
TCP proxy rewriting the advertised host to `127.0.0.1` (no broker mutation,
pure client-side networking shim). Bus facts themselves are untouched and
byte-verified by the projection.

### Performance acceptance — delta-only steady state, before/after on the real bus

- Before (previous implementation): every query re-read the entire bus from
  offset zero — 9686 facts, ~6.4s per query and growing linearly forever.
- After, measured: cold start **6.4s** (9686 facts, mode `cold-start`,
  checkpoint established at partition 0 offset 9801); second run **0.47s**
  (mode `incremental`, `new_message_count=0`); third run **0.29s**
  (`new_message_count=0`). Instrumented evidence: the projection status in
  every status response carries `mode`, `new_message_count`, and
  `checkpoints` — two consecutive runs show the second consumed only new
  offsets (zero), exactly the pitch's acceptance criterion.

### Q1 "¿Estado?" — `factory status`

Real bus: 1 exception (open intervention), 62 in-flight chains with phase and
age, lane occupancy evidence (dispatcher heartbeat `active_job_id` present,
heartbeat silence 8.8s), recent merges including PR #58. Concise JSON by
default; `--human` summary appended when requested.

### Q2 "¿Qué está produciendo la fábrica?" — `factory production`

Real bus: `summary.in_flight_count=62`, `recent_completed_count=10`,
`merged_count=6`; glanceable rows carry title, phase, PR, age, silence.

### Q3 "¿El trabajo X ya está?" — `factory work status <handle>`

- By PR number, negative case from the pitch: `factory work status 58` →
  `answer: yes, terminal`, `terminal_outcome: merged`, `matched_via:
  pr_number`, merge fact `2027-01-02T00:29:43Z` present in the timeline.
- By title fragment: `factory work status "Expressive endgame"` → same
  terminal merged answer, `matched_via: title_fragment`.
- By correlation prefix: `factory work status e3942659` → `matched_via:
  correlation_prefix`, outcome `merged`.
- Ambiguity: `factory work status e` → exit 2, instructional error
  "handle 'e' is ambiguous: it matches 8 work chains" with a candidate list
  (correlation id, title, PR, phase per candidate) — never a guess. A second
  real ambiguity (`"automatic notes assistance"` matching the original chain
  and its re-entry) demonstrated the same instructional shape.

### Q4 "¿Está trabada?" — `factory stalled`

Real bus: `answer: yes`, `stalled_count=50` at the 1h default threshold; top
stalled chain silent 171.9h with lane evidence
`dispatcher-lane-occupied-by-other-job`; escalated chains lane-classified as
`escalated-awaiting-operator`. Terminal verdicts (merged, cancelled,
not-buildable) excluded by construction — offline tests pin this.

### Offline verification

`tests/test_question_surface.py` (16 tests): stable section keys pinned, all
four questions, PR/prefix/title lookups, CLI ambiguity envelope, negative
case, no-stall and threshold cases, SDK never prints.
`tests/test_operational.py`: delta-only steady state proof (replay stub
asserts the second pass requests exactly the checkpointed offset), honest
rebuild on divergence, beyond-retention marking. Full suite: **896 passed,
11 skipped**.

## Implications

- The read path cost is now decoupled from bus size: steady state costs one
  metadata round-trip plus the delta. The full log is re-read only on cold
  start, schema drift, or proven divergence.
- A future dashboard consumes `factory_status`/`production_status` documents
  directly; the section keys are a pinned contract (`board_schema_version`).
- Judgment calls made under pitch ambiguity (surfaced, not silent): terminal
  outcome derives only from merge facts, cancellation-applied facts, and
  not-buildable verdicts — implementation/audit completions are NOT
  chain-terminal since a chain may legitimately continue (merge pending,
  re-dispatch). Liveness heartbeats are actor-health telemetry and never
  count as work chains. "Lane occupancy" is evidence-based: derived from the
  dispatcher heartbeat `active_job_id`, not from invented pipeline state.
