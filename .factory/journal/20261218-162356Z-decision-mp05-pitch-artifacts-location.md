---
type: decision
created_at: 2026-12-18T16:23:56Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# Approved pitch texts are preserved as artifacts under .factory/pitches/

## Context

Every approved pitch so far exists only in conversation. Ingesting the exact approved text as the first real event requires a canonical artifact. The open architecture questions already flagged final artifact paths as undecided.

## Entry

Approved pitch texts are preserved as markdown artifacts under `.factory/pitches/`, starting with MP-05. The Shaper authors the artifact as part of the approved handoff; it is shaping output, not implementation. Backfilling MP-01 through MP-04 pitch texts is optional future work, not MP-05 scope.

## Implications

The first real `pitch.approved` event embeds exactly the text of the canonical MP-05 artifact. Future ingestion flows read pitches from this location.

## Evidence

Shaper analysis during MP-05 round 2; required for the user-confirmed first real write of the MP-05 pitch.
