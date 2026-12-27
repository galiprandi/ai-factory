---
type: decision
created_at: 2026-12-27T01:45:00Z
author: operator
tags: [resilience, appetite, long-builds, timeouts, architecture-direction]
related: [20261227-013500Z-decision-impeccable-recovery-and-mp30-bet.md]
---

# Decision input: long builds are legitimate; resilience is the direction

## User direction

Build appetite/duration must be monitored, and when appetites grow too large the
factory should invest in more resilient alternatives. The user does not consider
it strange that a single build could run 8 hours in the near future.

## Shaper interpretation

This reframes timeout semantics across the factory:

- Timeout values are **cost-safety valves against runaway execution**, never a
  statement of how long legitimate work should take. Raising them is not the
  systemic fix for long workloads.
- The legitimate scaling direction is **interruption resilience**: incremental
  delivery (push per meaningful checkpoint), resumable/pass-based work,
  checkpoint-carrying retries, and build continuation semantics — so a build
  interrupted at hour 7 loses minutes, not everything.
- Appetite monitoring becomes an operational signal: pass/step duration,
  session token usage, and wall-clock distribution per workload type should be
  observable so shaping can split or restructure work before it becomes
  unrecoverable-in-practice.
- The 12-pass Impeccable timeout losses (two generations, ~3h of compute
  stranded) are the founding evidence: even a completed build was nearly lost
  because delivery was terminal rather than incremental.

## Consequences for future shaping

- Long-workload pitches should favor incremental delivery design from the
  start.
- Improvement backlog items on resumability, timeout classes, and checkpoint
  serialization are now connected to this direction rather than isolated
  frictions.
- MP-29's correction loop is a primitive form of continuation; the general
  capability (resume interrupted delivery/work) is a distinct future increment.
