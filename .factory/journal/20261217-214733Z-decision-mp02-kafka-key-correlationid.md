---
type: decision
created_at: 2026-12-17T21:47:33Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 requires Kafka key correlationid

## Context

The current laboratory topic has one partition, but future scaling could introduce multiple partitions. Kafka ordering is partition-scoped, so message keys affect causal ordering guarantees.

## Entry

For factory events, the Kafka message key must equal the event's `correlationid`.

## Implications

Events belonging to the same causal chain would map to the same partition if the topic later gains partitions. MP-02 must document this transport requirement, but Kafka publication remains outside scope.

## Evidence

User selected `correlationid` in the third MP-02 validation round.
