---
type: decision
created_at: 2026-12-19T15:30:00Z
author: shaper
tags: [roadmap, decomposition, happy-path]
related: [20261217-154015Z-decision-initial-decomposition-map.md]
supersedes: null
---

# Roadmap reordering: happy path first, operational maturity deferred

## Context

The user challenged the necessity of MP-08 (Progress Supervisor) and MP-09 (human intervention tooling) before proving the automated happy path. Shaper analysis confirmed: neither is required for the core chain pitch.approved → Builder → validators + Auditor → Merger.

## Entry

1. MP-08 (Progress Supervisor) and MP-09 (human intervention CLI/API) are DEFERRED until after the automated happy path is proven. They return when the factory runs unattended.
2. The validated human-intervention capability is NOT dropped: any human can already intervene at any point using the existing manual tooling (CLI publish/tail/query) — the walking skeleton tooling IS the intervention fallback. What is deferred is only the dedicated intervention tooling.
3. Priority order for the happy path: MP-12/13 (actor catalog + dispatcher + ephemeral runtime) → MP-14 Builder v1 → MP-15 deterministic validators → MP-16 semantic Auditor → MP-11 GitHub adapter + MP-17 Merger (ordering between these two open at shaping time) → MP-18 controlled self-experiment.
4. MP-10 (project registry) necessity will be evaluated at its shaping time — possibly also deferrable.
5. Rationale validated with user: validate the happy path first, find real defects, improve, then expand.

## Implications

Shaping continues at MP-12/13. The decomposition map remains the reference with this amendment.
