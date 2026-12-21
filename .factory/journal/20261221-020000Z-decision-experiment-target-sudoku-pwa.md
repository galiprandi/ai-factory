---
type: decision
created_at: 2026-12-21T02:00:00Z
author: shaper
tags: [experiment, github, mp11, sudoku]
related: [20261220-113000Z-decision-git-trust-boundary-architecture.md]
supersedes: null
---

# Experiment target: galiprandi/sudoku — build a Sudoku PWA from scratch

## Context

The trust-boundary decision delegated the first experiment target, Shaper criterion favoring a toy repo. The user then provided the target with real purpose.

## Entry

1. The experiment repository is `galiprandi/sudoku` (private), created empty via authenticated gh CLI on 2026-12-21. No cleanup needed — fresh repo.
2. The experiment's product goal: build a Sudoku PWA from scratch. This gives the factory's first end-to-end automation a real, verifiable product outcome rather than abstract busywork.
3. The fine-grained PAT (contents rw + pull-requests rw, scoped to galiprandi/sudoku) must be created manually by the user — fine-grained PATs cannot be provisioned through the gh API. It will be stored encrypted per the secrets-management skill as `~/secrets/ai-factory-github-pat`.
4. The broad-scope gh OAuth token on the host is NOT the factory credential — least-privilege scoping is the point of the trust architecture.

## Implications

MP-11 evidence runs against the real sudoku repo. MP-18's controlled self-experiment gains a concrete product definition. The factory itself (penguin repo) remains untouched by automated actors for now.
