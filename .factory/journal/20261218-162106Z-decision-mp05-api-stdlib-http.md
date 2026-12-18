---
type: decision
created_at: 2026-12-18T16:21:06Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# MP-05 API implemented with Python stdlib HTTP, zero new dependencies

## Context

The user delegated API technology to Shaper judgment. FastAPI/Flask would introduce new dependency supply-chain surface; the repository consistently maintains a minimal pinned toolchain.

## Entry

The MP-05 ingestion API uses the Python standard library HTTP server machinery. No new runtime dependencies are introduced in MP-05.

## Implications

The API is deliberately plain: manual routing, manual JSON handling, explicit error responses. If v1 outgrows this posture, a later pitch must explicitly propose a framework.

## Evidence

User delegation in MP-05 interrogation round 1; Shaper judgment recorded here as the binding decision.
