---
type: decision
created_at: 2026-12-18T11:48:47Z
author: shaper
tags: [mp03, sdk, events, kafka]
related: []
supersedes: null
---

# MP-03 retry policy: client-level retries with explicit delivery timeout

## Context

Transient broker/network failures need a retry posture. Application-level retry loops risk duplicates at the application layer and add complexity; fail-fast with no retries is fragile.

## Entry

The SDK relies on librdkafka client-level retries governed by an explicit `delivery.timeout.ms`, and reports a definitive success or failure outcome to the caller. The SDK does not implement its own application-level retry loop in MP-03.

## Implications

The caller receives clear failure outcomes; retry behavior inside the client is safe because producer idempotence is mandatory per the reliability decision.

## Evidence

User delegated this decision to Shaper judgment in MP-03 interrogation round 2.
