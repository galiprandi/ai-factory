---
type: decision
created_at: 2026-12-17T15:40:04Z
author: shaper
tags: [events, policies, integrity]
related: []
supersedes: null
---

# Constraints travel in events; environment policies live in actors

## Context

Requirements such as validation needs could live in event payloads or actor configuration. Each option alone creates either rigidity or safety risk.

## Entry

Work-specific constraints travel inside the event. Environment or organization policies live in actors.

Actor policies may strengthen constraints but must never weaken a constraint carried by the work itself.

## Implications

A pitch can require validation regardless of local workflow configuration. A Merger may impose stricter repository or organizational rules, but cannot ignore a requirement embedded in the approved work.

## Evidence

User approved the hierarchy after a pros/cons comparison.
