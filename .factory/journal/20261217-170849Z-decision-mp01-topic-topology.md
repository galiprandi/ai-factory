---
type: decision
created_at: 2026-12-17T17:08:49Z
author: shaper
tags: [mp01, redpanda, kafka]
related: []
supersedes: null
---

# MP-01 topic topology uses one primary event topic

## Context

The factory requires total traceability and simple replay during the initial laboratory phase. Multiple domain topics would complicate reconstruction of a global event timeline before the event model is validated.

## Entry

For v1, factory events will use one primary topic: `ai-factory.events.v1`. A separate dead-letter topic `ai-factory.deadletter.v1` will exist for events that cannot be processed. A separate smoke topic `ai-factory.smoke.v1` will exist exclusively for raw connectivity tests so the primary event log is not contaminated.

## Implications

CloudEvents type and schema metadata must carry semantic meaning because topic names will not encode every event type. Dead-letter handling and schemas remain outside MP-01.

## Evidence

User selected one primary topic, requested the `ai-factory` prefix, and approved a dedicated smoke topic.
