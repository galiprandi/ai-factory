---
type: decision
created_at: 2026-12-17T15:40:15Z
author: shaper
tags: [decomposition, roadmap, micro-pitches]
related: []
supersedes: null
---

# Approved initial decomposition map

## Context

After high-level interrogation, the factory was decomposed into candidate micro-pitches. The map is a working reference, not an implementation order frozen forever.

## Entry

The approved initial decomposition is:

- MP-00 Experiment journal bootstrap
- MP-01 Local Kafka laboratory
- MP-02 Base event contract
- MP-03 Event SDK/core
- MP-04 Event CLI
- MP-05 Ingestion API and `pitch.approved`
- MP-06 Manual-actor walking skeleton
- MP-07 Minimal work projection
- MP-08 Progress Supervisor v0
- MP-09 Human intervention CLI/API
- MP-10 Minimal project registry
- MP-11 Minimal GitHub adapter
- MP-12 Actor Catalog plus Dispatcher
- MP-13 Ephemeral ACP runtime
- MP-14 Builder v1
- MP-15 Deterministic validators v1
- MP-16 Semantic Auditor v1
- MP-17 Merger v1
- MP-18 Controlled self-experiment end-to-end

Gatekeeper/Intake Inspector and alternative test-writing actors are deferred to a later catalog expansion phase.

## Implications

MP-00 is the first micro-pitch to implement because preserving knowledge is the immediate risk. Every later micro-pitch requires detailed shaping before implementation.

## Evidence

User approved the decomposition map and selected MP-00 as first shaping target.
