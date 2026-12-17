---
type: decision
created_at: 2026-12-17T17:39:34Z
author: shaper
tags: [mp01, redpanda, kafka, approval]
related: []
supersedes: null
---

# MP-01 approved as a bet with no-default broker URL amendment

## Context

The Shaper presented the MP-01 full pitch with a BET recommendation and final alignment questions covering shared-broker risk, exclusions, URL portability, and approval.

## Entry

The user explicitly approved MP-01 as a BET, subject to the amendment that the broker bootstrap URL must have no default and must be explicitly configured in every environment. The user accepted the residual risk of using the shared development broker without ACL isolation, confirmed the exclusion of CloudEvents/schemas/schema registry/SDK/CLI/API from MP-01, and accepted explicit configuration as the portability trade-off.

## Implications

MP-01 may be handed to a Builder only in its amended form. Any implementation using a hidden default broker URL violates the approved pitch.

## Evidence

User selected `Apruebo BET` in final MP-01 alignment after selecting `Sin default` for broker URL configuration.
