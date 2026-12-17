---
type: decision
created_at: 2026-12-17T22:03:19Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 requires event time and JSON content type

## Context

CloudEvents v1.0 makes `time` and `datacontenttype` optional, but the factory requires stronger traceability and deterministic payload interpretation.

## Entry

Every factory event must carry `time` as an RFC3339 UTC timestamp and `datacontenttype` with value `application/json`.

## Implications

Factory validation is stricter than the base CloudEvents specification. Fixtures must cover missing and malformed values for both attributes.

## Evidence

User selected `Exigir ambos` in the final MP-02 validation round after the Shaper verified CloudEvents v1.0 optionality.
