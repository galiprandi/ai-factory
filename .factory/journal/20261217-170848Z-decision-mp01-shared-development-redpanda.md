---
type: decision
created_at: 2026-12-17T17:08:48Z
author: shaper
tags: [mp01, redpanda, kafka]
related: [20261217-170008Z-correction-existing-redpanda-development-use.md]
supersedes: null
---

# MP-01 uses the shared development Redpanda

## Context

The existing Redpanda instance is managed by Coolify and shared by other local projects, but the user clarified that it is intended for local development rather than real production use.

## Entry

MP-01 will use the existing shared Redpanda instance. The factory must not consume, modify, or delete unrelated topics. Factory-owned topics must use the `ai-factory` namespace.

## Implications

The factory depends on external local infrastructure during MP-01. This is acceptable for the laboratory but must remain configurable so a different broker URL can be used later.

## Evidence

User clarification and validation round for MP-01.
