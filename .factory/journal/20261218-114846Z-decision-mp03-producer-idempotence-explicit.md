---
type: decision
created_at: 2026-12-18T11:48:46Z
author: shaper
tags: [mp03, sdk, events, kafka]
related: []
supersedes: null
---

# MP-03 producer reliability: explicit idempotence and acks=all

## Context

MP-03 needs a concrete producer reliability posture. Evidence verified during shaping: librdkafka (confluent-kafka 2.x) defaults `enable.idempotence` to false, which allows duplicates and reordering under retries; Redpanda supports idempotent producers and enables broker-side support by default; idempotence requires `acks=all` and retries > 0. Full transactions are unnecessary for publishing one event at a time.

## Entry

The SDK must configure producers explicitly with `enable.idempotence=true`, `acks=all`, and `allow.auto.create.topics=false`. Kafka transactions are out of scope for MP-03.

## Implications

Publish reliability is session-scoped producer idempotence, not end-to-end exactly-once semantics. Application-level deduplication and consumer idempotency remain separate later concerns.

## Evidence

User delegated this decision to Shaper judgment in MP-03 interrogation round 2. Confluent/Redpanda documentation verified during shaping.
