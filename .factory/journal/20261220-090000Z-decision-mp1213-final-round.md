---
type: decision
created_at: 2026-12-20T09:00:00Z
author: shaper
tags: [mp12, mp13, dispatcher]
related: [20261219-164500Z-decision-mp1213-round-decisions.md]
supersedes: null
---

# MP-12/13 final round: resolution loop and resource limits

## Entry

1. Resolution loop: delegated — decided automatic re-dispatch. The dispatcher consumes `human_intervention.resolved` caused by its request and re-launches the original triggering event. Rationale: manual re-triggering is friction-prone and the dedup store would silently stall work; the closed loop is small and honest.
2. Resource limits: user chose strict conservative — 1 job at a time, tight per-container CPU/memory limits. Maximum protection of the shared homelab; zero parallelism in v0.

## Process note

User correction during shaping: interrogation must complete one question at a time before any pitch presentation; the full pitch text belongs in the canonical artifact, with only a brief summary presented conversationally. Recorded as durable process guidance in `.agents/agents/shaper/` operational practice (this journal entry is the binding record for the experiment).
