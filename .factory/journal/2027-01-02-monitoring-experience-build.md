---
type: evidence
created_at: 2027-01-02T01:52:00Z
author: builder
tags: [monitoring, cli, projection]
related: [2027-01-01-unified-operator-cli.md]
supersedes: null
---

# Factory CLI monitoring experience: exception-first board, actor health, chain phases

## Context

Builder implementation of the approved pitch "factory CLI monitoring experience".
The unified CLI (PR #27) treated the bus as an undifferentiated event stream:
real dogfooding showed `chains list` returning thousands of heartbeat
pseudo-chains. This build defines the monitoring experience itself. The
companion terminal-folding pitch (944b6544) had not merged when this built;
both concerns are implemented here as the pitch explicitly permitted.

## Entry

Implementation claims (NOT acceptance evidence — independent audit required):

- `ai_factory_ops/monitoring.py`: pure projection-layer derivations over
  existing bus facts. Work-vs-telemetry discrimination is mechanical: a
  correlation group is a work chain only when it carries a work-anchor fact
  (intake submission, pitch approval, implementation completion). Liveness
  heartbeats can never constitute a chain — the exact noise class that
  produced the 7836 pseudo-chains is structurally excluded.
- Lifecycle phases (intake/gatekeeper/build/audit/merge/correction) are
  derived causally per chain; correction-loop audits of superseded
  implementations fold away (same causal rule as the work projection);
  underivable states return `unknown` instead of guessing.
- Terminal folding: merged, cancelled (work_cancellation.applied), and
  not-buildable-at-the-gate chains are terminal and never appear in the
  default live board.
- `factory status` is exception-first: attention_required, exception_count,
  exceptions object naming pending interventions, stalled chains (>4h silent,
  conservative threshold given jobs emit no intermediate facts), stale
  actors (>10min heartbeat silence), probe holds, invalid bus messages.
  Healthy factory output measured at 15 lines of JSON (test asserts <=25).
  Board rows are opt-in via `--board`; verbosity is never default.
- `actors health` projects heartbeat telemetry as actor health (component,
  last-seen, age, freshness, busy/idle, probe-hold evidence).
- Lane positions: FIFO per target repository derived from chain start times,
  consistent with the per-repo concurrency limit default of 1. Chains whose
  target repository is not derivable carry lane: null honestly.
- LLM roundtrip extended: the scripted zero-documentation agent now answers
  "does anything require attention?" from the tool alone; transcript evidence
  at .factory/evidence/factory-cli-roundtrip/roundtrip-transcript.json
  (verdict: pass, attention_question: answered).
- Offline suite: 922 tests pass with network hard-disabled.

## Ambiguity resolutions surfaced (per working instructions)

- "Exhausted-retry or errored jobs" cannot be derived from bus facts: job
  attempts emit no per-attempt events (job ids are local filesystem
  identities: `<trigger-event-id>-attempt-<n>-<hex>`). The derivable evidence
  is implemented instead: probe holds (bus-visible liveness evidence of model
  incapacity) and chain silence beyond the stall threshold. No semantics
  invented; no escalation needed since the pitch's exceptions list is
  explicitly bounded to what is "derivable from bus facts".
- Stall threshold (4h) and actor staleness window (10min) are projection
  parameters with conservative defaults, exposed as SDK parameters.

## Implications

- The acceptance criterion "against the real production bus" remains to be
  verified by audit against live bus state; offline fixtures cannot prove it.
- The bus-unreachable roundtrip outcome is itself truthful: degraded
  monitoring requires attention.

## Evidence

- tests/test_factory_monitoring.py (32 tests): telemetry-never-chains
  mechanical test, phase derivation per lifecycle stage, terminal folding
  regression, exception-first status, actor health, lane positions, drill-down.
- tests/no_network_runner.py full run: 922 tests OK (skipped=11).
