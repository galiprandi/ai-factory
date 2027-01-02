---
type: correction
created_at: 2027-01-02T08:20:00Z
author: builder
tags: [monitoring, cli, correction, dogfooding]
related: [2027-01-02-monitoring-experience-build]
supersedes: null
---

# Monitoring experience — correction cycle 1 (audit findings A and B)

## Context

The independent auditor rejected the monitoring-experience delivery on two
written requirements: (A) no verification of `factory status` against the
real production bus existed anywhere; (B) `derive_exceptions` never
considered lane position when judging stalls, despite the pitch's binding
parenthetical "lane position considered". This entry records the corrections.

## Correction B — lane-aware stall judgment

`derive_exceptions` now skips stall-flagging any chain whose lane position is
greater than 1. Rationale, straight from the pitch: a chain queued behind
other chains in its lane is silent BY DESIGN — the lane leader owns the
executor — so queue silence is queue discipline, not a stall. Only
lane-active chains (position 1) and chains whose lane cannot be derived are
stall-judged. `derive_lane_positions` already ran over live rows in ops
before exception derivation; the derivation simply never consumed the
annotation. Now it does.

The auditor's exact counterexample is reproduced as a mechanical test: three
chains in the same lane, all silent beyond the threshold — only the lane
leader (position 1) is flagged; positions 2 and 3 are not. Complementary
tests cover: follower silence never flagged while leader is; lane-less chains
remain stall-judged (they cannot appeal to queue discipline). Direct
execution of the counterexample pre-fix flagged all three chains; post-fix
flags exactly the leader.

## Correction A — real production bus dogfood

The broker advertises `lenovo.local` (mDNS), unresolvable in this container;
TCP scan found the Redpanda listener reachable at the host-gateway address
`172.17.0.1:9092`. Using the repository-carried `kafka_shim` transport
(exactly the sanctioned sandboxed-environment path documented in
docs/operations.md), the real-bus dogfood was executed:

`AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=172.17.0.1:9092 PYTHONPATH=kafka_shim python3 scripts/factory status`

Result against live bus state (9651 facts): `attention_required: true`,
`exception_count: 4`, naming exactly:

- 1 pending intervention `dfa6a4ac-…` ("Automated actor retries exhausted",
  since 2027-01-02T01:15:33Z)
- 2 stalled chains: `b069f593-…` (ai-factory lane leader, phase merge, silent
  ~116h) and `eae96974-…` (sudoku lane leader, phase merge, silent ~171h)
- 15 invalid bus messages

Every named exception was independently verified against raw bus state by a
scan that does not use the monitoring projection code:

- the intervention request fact exists on the bus and ZERO
  `human_intervention.resolved` facts anywhere reference it (neither via
  causationid nor data payload) — genuinely open;
- both stalled chains' latest facts (2026-12-28T12:17:10Z and
  2026-12-26T05:31:48Z) are far beyond the 4h stall threshold, AND both are
  the position-1 chains of their respective lanes (verified: of the 37 live
  chains, exactly these two hold lane position 1) — so lane-aware stall
  judgment still correctly flags them, which simultaneously validates
  correction B against production-shaped data: the other 35 live chains are
  queued (positions 2..20) and are correctly NOT flagged despite many being
  silent for days;
- the invalid-message raw count is exactly 15;
- actor health: one heartbeat-carrying actor (actor-dispatcher), age 8.6
  seconds, fresh — matching the status output's actor_count 1, fresh_count 1.

The output is 47 lines of JSON including the envelope framing; the
exceptions-bearing `data` payload itself remains compact, and the healthy
factory case remains within the ~25-line budget as previously verified
offline. When exceptions exist the pitch requires them named — which is
exactly what the output does; the ~25-line budget binds the healthy case.

Evidence files:

- `.factory/evidence/monitoring-realbus/factory-status-realbus.json` —
  verbatim CLI output against the production bus
- `.factory/evidence/monitoring-realbus/raw-bus-crosscheck.json` —
  independent raw-scan verification of every named exception

## Implications

- Both auditor findings are addressed with production evidence; the
  acceptance criterion "against the real production bus" is now satisfied by
  direct dogfooding, not deferred.
- A notable production observation: 35 of 37 live chains are queued in lanes
  — lane-aware stall judgment is not an edge case but the dominant case, and
  without correction B the status output would have flooded operators with
  false-positive stalls.

## Evidence

- tests/test_factory_monitoring.py: 38 tests, all passing (35 pre-correction
  + 3 new lane-aware stall tests).
- Full offline suite: 925 tests OK (skipped=11), network hard-disabled.
- Real-bus execution transcript and cross-check artifacts under
  `.factory/evidence/monitoring-realbus/`.
