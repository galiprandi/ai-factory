---
type: decision
created_at: 2026-12-18T11:45:51Z
author: shaper
tags: [mp03, sdk, events]
related: []
supersedes: null
---

# MP-03 boundary: construct, validate, publish

## Context

MP-03 shaping required fixing the exact capability boundary of the event SDK/core. The validated ingestion layering says CLI and API sit over a reusable SDK, but MP-02 explicitly prohibited implementing that SDK.

## Entry

MP-03 scope is an SDK/core that constructs, validates, and publishes factory events. Consumption is used only as integration evidence inside tests or harnesses; MP-03 does not expose a reusable public consumption API.

## Implications

Consumer-side deserialization, subscription, and actor-facing read APIs remain open for a later micro-pitch. MP-03 must still prove real Kafka transport empirically.

## Evidence

User answer in MP-03 interrogation round 1.
