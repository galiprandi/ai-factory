---
type: decision
created_at: 2026-12-17T22:03:20Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 requires UUID syntax for event id

## Context

CloudEvents requires `id` to be a non-empty string unique with `source`, but does not mandate a concrete identifier format. The factory needs simple validation and idempotency-friendly identifiers.

## Entry

Every factory event `id` must be a syntactically valid UUID. A specific UUID version such as v4 or v7 is not required.

## Implications

MP-02 fixtures must include valid UUID identifiers and reject malformed identifiers. Producer uniqueness remains a semantic requirement beyond simple schema validation.

## Evidence

User selected `UUID syntax` in the final MP-02 validation round.
