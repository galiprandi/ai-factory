---
type: decision
created_at: 2026-12-19T16:45:00Z
author: shaper
tags: [mp12, mp13, dispatcher, intervention]
related: []
supersedes: null
---

# MP-12/13 interrogation decisions: failure handling, retries, escalation

## Context

MP-12/13 combined shaping interrogation, one-at-a-time rounds. The user corrected the process: thorough interrogation before any BET question.

## Entry

User decisions:

1. Failure detection: the actor is expected to ALWAYS emit its completion fact. A container finishing or failing WITHOUT the expected event is a failure — full signal set: exit status, timeout, missing expected fact. Logs are always retained per job for post-mortem.
2. Retries: 2 retries with waiting/backoff between attempts (up to 3 total) — absorbs transient failures.
3. Escalation: when retries exhaust, the dispatcher emits a fact to the bus — human learns through existing CLI tooling. This brings `human_intervention.requested` (validated conceptually) into scope.
4. Dispatcher lifecycle: delegated — decided dockerized with restart policy, consistent with the homelab.

Shaper decisions within judgment:

- The dispatcher consumes `human_intervention.resolved` caused by its request and re-dispatches the original triggering event — minimal closed loop; otherwise escalated work stalls forever behind the dedup store.
- `human_intervention.resolved` is published by humans through the existing generic CLI publish — no dedicated tooling (MP-09 stays deferred).
- Both intervention event types need contracts v1 in this pitch since the dispatcher emits/consumes them.
- Causal chain does the referencing: intervention requests are caused by the triggering event; resolutions caused by the request.

## Implications

The pitch scope grows relative to the initial draft: intervention contracts, retry machinery with backoff, completion-fact verification, resolution re-dispatch loop, per-job log retention. Still no supervisor logic, no real harness containers, no new orchestration abstractions.
