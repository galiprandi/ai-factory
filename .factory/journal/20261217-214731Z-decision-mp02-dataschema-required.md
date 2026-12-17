---
type: decision
created_at: 2026-12-17T21:47:31Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 requires dataschema consistent with event type

## Context

A versioned event type can map to a payload schema through a local registry, but CloudEvents also provides the standard `dataschema` attribute. Using both improves event self-containment at the cost of controlled redundancy.

## Entry

Every factory event must carry `dataschema` as a logical URI identifying the payload schema. The local contract registry must validate that `dataschema` is consistent with the versioned event `type`.

## Implications

MP-02 must define the logical schema URI convention and fixture coverage for matching and mismatching `type`/`dataschema` combinations.

## Evidence

User selected `Exigir dataschema` in the third MP-02 validation round.
