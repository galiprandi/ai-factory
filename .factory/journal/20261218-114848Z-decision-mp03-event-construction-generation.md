---
type: decision
created_at: 2026-12-18T11:48:48Z
author: shaper
tags: [mp03, sdk, events, kafka]
related: []
supersedes: null
---

# MP-03 event construction: SDK generates id, time, specversion with optional override

## Context

If every caller had to supply `id`, `time`, and `specversion`, the SDK would degrade into a thin validator and callers could produce inconsistent envelopes. At the same time, deterministic tests and fixtures need controlled values.

## Entry

The SDK generates `id` (UUID), `time` (canonical UTC `Z`), and `specversion` (`1.0`) by default. Callers may optionally override them explicitly, primarily for deterministic tests and evidence.

## Implications

Production callers get correct envelope mechanics by default; test code can still reproduce exact byte-level expectations.

## Evidence

User delegated this decision to Shaper judgment in MP-03 interrogation round 2.
