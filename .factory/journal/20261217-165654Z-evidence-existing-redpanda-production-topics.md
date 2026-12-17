---
type: evidence
created_at: 2026-12-17T16:56:54Z
author: shaper
tags: [mp01, redpanda, evidence, risk]
related: []
supersedes: null
---

# Existing Redpanda contains production topics

## Context

During MP-01 feasibility verification, the Shaper inspected the existing Redpanda instance that the user initially chose to reuse.

## Entry

The existing Redpanda is managed by Coolify, marked as production infrastructure and already contains topics for other projects, including `ar.arcus.*` and `cx.yumi-reports.*` topics.

## Implications

Using this broker directly for laboratory experiments creates a contamination and integrity risk for unrelated production event streams. Any reuse decision needs explicit isolation, namespace rules and access boundaries, or a dedicated Redpanda instance.

## Evidence

`docker inspect` showed Coolify production labels and persistent volume configuration. `rpk topic list` showed existing project topics.
