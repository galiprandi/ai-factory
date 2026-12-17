---
type: correction
created_at: 2026-12-17T17:00:08Z
author: shaper
tags: [mp01, redpanda, correction]
related: [20261217-165654Z-evidence-existing-redpanda-production-topics.md]
supersedes: null
---

# Existing Redpanda is intended for local development despite production labels

## Context

Inspection showed Coolify `production` labels and existing project topics in the shared Redpanda instance, which initially suggested a strong contamination risk.

## Entry

The user clarified that although the instance is labeled production in Coolify and used by other projects, none of those uses are production workloads. The instance is intended for local development on that machine.

## Implications

Sharing the existing Redpanda is acceptable for MP-01 if factory topics are namespaced and the factory does not consume or modify unrelated topics. The production-label evidence should not be treated as proof of real production use.

## Evidence

Explicit user correction after the Shaper presented inspection evidence.
