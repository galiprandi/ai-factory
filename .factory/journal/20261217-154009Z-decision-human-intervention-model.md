---
type: decision
created_at: 2026-12-17T15:40:09Z
author: shaper
tags: [human-in-loop, intervention, autonomy]
related: []
supersedes: null
---

# Human intervention model and escalation hierarchy

## Context

Human intervention is necessary for control, but excessive intervention makes the human the bottleneck of the factory.

## Entry

The human is modeled as an actor. Any actor may emit `human_intervention.requested` with context and available options. The work remains paused until `human_intervention.resolved` is published. In v1 this is handled through minimal CLI/API rather than a full dashboard.

The escalation hierarchy is: resolve automatically within rules, retry transient technical failures, reject when rules require rejection, and escalate to a human only when business judgment, irreversible decision-making or unsafe ambiguity remains.

## Implications

Human intervention is a controlled exception path, not a universal fallback. Every intervention must be traceable through events.

## Evidence

User approved the human actor model, minimal CLI/API for v1 and the escalation hierarchy.
