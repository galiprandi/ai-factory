---
type: decision
created_at: 2026-12-17T17:08:50Z
author: shaper
tags: [mp01, redpanda, kafka]
related: []
supersedes: null
---

# MP-01 requires explicit topic bootstrap

## Context

The shared Redpanda instance has `auto_create_topics_enabled: true`. Relying on auto-create could hide topic name mistakes and contaminate the shared namespace.

## Entry

MP-01 must explicitly create and verify the factory topics instead of depending on broker auto-create behavior.

## Implications

The implementation must include reproducible topic bootstrap and verification behavior. It does not require changing the shared broker's global auto-create configuration.

## Evidence

User approved explicit topic creation after the Shaper identified auto-create as a contamination risk.
