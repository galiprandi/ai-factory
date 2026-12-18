---
type: decision
created_at: 2026-12-18T16:21:04Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# MP-05 scope: pitch.approved contract plus minimal ingestion API together

## Context

MP-05 in the original decomposition couples the ingestion API and `pitch.approved`. Round 1 confirmed this coupling rather than splitting contract-first.

## Entry

MP-05 includes both the `pitch.approved` v1 payload contract and a minimal HTTP ingestion API that validates and publishes. It is the complete but bounded ingestion walking skeleton.

## Implications

The pitch must control API surface tightly: minimal endpoints, local laboratory posture, no web framework expansion.

## Evidence

User answer in MP-05 interrogation round 1.
