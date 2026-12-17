---
type: decision
created_at: 2026-12-17T15:40:12Z
author: shaper
tags: [github, merge, autonomy]
related: []
supersedes: null
---

# Source control and merge policy for v1

## Context

The factory needs a concrete source-control provider and merge posture for its first end-to-end experiment.

## Entry

GitHub is the first source-control provider. In v1, the Merger may auto-merge if all required validations pass, even when the target is the factory itself.

This decision supersedes the earlier intermediate idea that self-modification would always require a human merge gate. Because self-modification remains risky, deterministic validation, idempotency, fallback manual operation and recovery paths become integrity-critical.

## Implications

Auto-merge does not mean careless merge. If required validation is missing, failed or ambiguous, the Merger must not treat the work as mergeable.

## Evidence

Explicit user choice of GitHub first and final resolution of the merge-policy contradiction in favor of auto-merge when all validations pass.
