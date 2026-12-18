---
type: decision
created_at: 2026-12-18T16:23:53Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# pitch.approved v1 payload fields: title and pitch_text only

## Context

The user delegated the exact minimum field set. The envelope already carries who (`actor`), when (`time`), event identity (`id`), and chain identity (`correlationid`). Duplicating any of those inside the payload would create competing sources of truth.

## Entry

The `pitch.approved` v1 payload has exactly two required fields: `title` (non-empty string) and `pitch_text` (non-empty string containing the complete approved pitch). No slug, no workflow metadata, no duplicated envelope data. The schema is strict (`additionalProperties: false`); additions require a new contract version.

## Implications

The work chain is identified by the root event's `correlationid`, not by any payload field. Human-readable reference happens through `title` and the event id.

## Evidence

User delegation in MP-05 interrogation round 2; Shaper judgment recorded here as the binding decision.
