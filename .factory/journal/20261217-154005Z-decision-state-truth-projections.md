---
type: decision
created_at: 2026-12-17T15:40:05Z
author: shaper
tags: [kafka, projections, state]
related: []
supersedes: null
---

# Kafka is historical truth; projections represent current state

## Context

Kafka can preserve facts, but replaying a raw log is not a practical way to answer the current state of every work item.

## Entry

Kafka is the source of historical truth. Projections are derived representations of current state and can always be rebuilt from events.

Projections do not compete with Kafka as source of truth.

## Implications

The architecture should treat operational state views as disposable derivatives. This enables debugging, progress tracking, human intervention queues and future watchdogs without weakening traceability.

## Evidence

User approved projections after the distinction between historical truth and queryable state was explained.
