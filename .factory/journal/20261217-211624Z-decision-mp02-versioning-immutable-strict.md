---
type: decision
created_at: 2026-12-17T21:16:24Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# Published event contract versions are immutable

## Context

The factory depends on reliable historical interpretation of events. Silent or loosely compatible changes inside the same version would weaken replay and auditability.

## Entry

A published event contract version is immutable. Any payload or envelope contract change requires a new version, such as `v2`, or a new versioned event type.

## Implications

MP-02 must document and test immutable version discipline. It must not rely on informal backward-compatible mutation within a published version.

## Evidence

User selected `Inmutable estricto` in the first MP-02 validation round.
