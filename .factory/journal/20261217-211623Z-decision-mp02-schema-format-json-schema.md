---
type: decision
created_at: 2026-12-17T21:16:23Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 uses JSON Schema for event payload contracts

## Context

Payload schemas must be strict, versioned, and local to the repository during v1. JSON Schema, Avro, and Protobuf offer different trade-offs in readability, tooling, and evolution mechanics.

## Entry

MP-02 will use JSON Schema for event payload contracts and fixture validation.

## Implications

The initial contract toolchain remains readable and directly compatible with JSON payloads. Avro, Protobuf, and external schema registry integration are outside v1 unless reshaped later.

## Evidence

User selected `JSON Schema` in the first MP-02 validation round.
