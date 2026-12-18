---
type: decision
created_at: 2026-12-18T16:21:05Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# pitch.approved v1 payload: full pitch text plus minimal structured metadata

## Context

Payload design options ranged from full structural decomposition to external references. The user chose self-contained full text plus metadata.

## Entry

The `pitch.approved` v1 payload embeds the complete pitch text and carries only minimal structured metadata. It does not decompose pitch sections into structured schema fields and does not rely on external artifact references.

## Implications

Events remain self-contained and replayable per the validated payload self-containment decision. Exact required/optional field list is shaped in round 2.

## Evidence

User answer in MP-05 interrogation round 1.
