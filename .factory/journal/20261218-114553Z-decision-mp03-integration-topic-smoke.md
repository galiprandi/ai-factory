---
type: decision
created_at: 2026-12-18T11:45:53Z
author: shaper
tags: [mp03, sdk, events]
related: []
supersedes: null
---

# MP-03 transport integration evidence uses only the smoke topic

## Context

MP-03 must prove the real Kafka transport mapping empirically, but `ai-factory.events.v1` is the primary operational event log and must not be polluted with artificial fixture events. MP-01 created `ai-factory.smoke.v1` exactly for non-operational connectivity traffic.

## Entry

All MP-03 real-broker integration evidence writes exclusively to `ai-factory.smoke.v1`. No fixture or test event may be written to `ai-factory.events.v1` or `ai-factory.deadletter.v1`, and no new topic is created.

## Implications

The integration evidence is slightly less realistic than writing to the final topic, but preserves the integrity of the primary event log and the approved MP-01 topic topology.

## Evidence

User answer in MP-03 interrogation round 1.
