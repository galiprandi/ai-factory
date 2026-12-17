---
type: decision
created_at: 2026-12-17T15:40:06Z
author: shaper
tags: [v1, scope, boundaries]
related: []
supersedes: null
---

# V1 scope boundaries

## Context

The full vision includes multi-repo support, deployment, observability, dashboards and multiple workflow flavors. Carrying all of that into v1 would explode scope.

## Entry

V1 reaches merge, not deploy or post-merge observability. It supports one initial project, and the first experiment target is the factory itself. GitHub is the first source-control provider. Docker Compose local is the initial runtime environment.

Manual bootstrap is accepted until a minimal path exists. After that, the factory can begin modifying itself.

## Implications

Multi-repo orchestration, post-deploy observability, dashboard-quality UX and broad enterprise adapters are outside the first implementation boundary unless later reshaped.

## Evidence

Explicit user answers across the high-level interrogation rounds.
