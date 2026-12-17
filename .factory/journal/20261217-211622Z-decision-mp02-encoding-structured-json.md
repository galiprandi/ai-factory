---
type: decision
created_at: 2026-12-17T21:16:22Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 uses structured CloudEvents JSON for Kafka values

## Context

CloudEvents can be represented in Kafka as structured JSON values or as binary-mode metadata in headers plus payload in values. The laboratory prioritizes traceability, debuggability, and simple validation.

## Entry

For v1, factory events will use structured CloudEvents JSON as the complete Kafka message value. Binary Kafka binding is outside MP-02.

## Implications

Event metadata and payload travel together in one self-contained JSON document. This trades some efficiency for inspectability and simpler replay/validation.

## Evidence

User selected `Structured JSON` in the first MP-02 validation round.
