---
type: decision
created_at: 2026-12-17T17:08:52Z
author: shaper
tags: [mp01, redpanda, kafka]
related: []
supersedes: null
---

# MP-01 excludes broker provisioning and verifies persistence without mutation

## Context

The shared Redpanda instance already runs outside the repository with a persistent volume. Creating another broker or restarting the Coolify-managed service would expand risk and scope.

## Entry

MP-01 must not create another broker, must not create Docker Compose broker infrastructure, and must not restart or mutate the Coolify-managed Redpanda service. Persistence is satisfied by verifying existing persistent configuration and documenting evidence. MP-01 must include reproducible repository tooling for topic bootstrap, verification, and smoke produce/consume behavior.

## Implications

MP-01 validates access to an external dependency rather than provisioning the event backbone. Future compose definitions must treat Redpanda as an external configurable dependency unless reshaped.

## Evidence

User approved the no-compose boundary, reproducible tooling, and verification without touching the service.
