---
type: decision
created_at: 2026-12-17T15:40:07Z
author: shaper
tags: [workflow, shape-up, actors]
related: []
supersedes: null
---

# Initial workflow shape and actor chain

## Context

The factory must not be tied to a single methodology, but the first implementation needs one concrete workflow flavor.

## Entry

The initial configuration is Shape Up-like: Shaper, Builder, semantic Auditor, deterministic validators, Progress Supervisor and Merger.

The conceptual chain is `Shaper -> Builder -> deterministic validators + semantic Auditor -> Progress Supervisor -> Merger`, with human intervention available at any point when policy requires it.

The first validated event enters the bus only after explicit user approval of a pitch.

## Implications

The architecture should support other workflow flavors later, but v1 optimizes for this concrete chain.

## Evidence

User approved the initial chain and confirmed Shape Up-style actors for fabricating the factory.
