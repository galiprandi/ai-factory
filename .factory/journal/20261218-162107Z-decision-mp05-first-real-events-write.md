---
type: decision
created_at: 2026-12-18T16:21:07Z
author: shaper
tags: [mp05, ingestion, pitch-approved]
related: []
supersedes: null
---

# MP-05 evidence writes the first real event to ai-factory.events.v1

## Context

`ai-factory.events.v1` is still virgin: every evidence operation so far used the smoke topic to avoid polluting the primary log. MP-05 introduces the first real domain event type, and the user confirmed this is the moment the primary log begins.

## Entry

MP-05 integration evidence includes publishing the first real `pitch.approved` event to `ai-factory.events.v1`. The exact content of that first event is a round-2 shaping question.

## Implications

Evidence operations in MP-05 must distinguish mechanical tests (smoke topic) from the deliberate first real write (events topic). The first write is one controlled, meaningful event, not repeated test traffic.

## Evidence

User answer in MP-05 interrogation round 1.
