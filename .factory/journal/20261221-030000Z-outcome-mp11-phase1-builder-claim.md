---
type: outcome
created_at: 2026-12-21T03:00:00Z
author: shaper
tags: [mp11, builder-claim]
related: []
supersedes: null
---

# MP-11 phase 1 — Builder completion claim (not acceptance)

## Entry

Builder reports phase 1 complete: adapter library (`ai_factory_github/`: secrets, policy, adapter) + CLI. 334 offline tests green (74 new), no-network PASS. Zero real GitHub operations performed; mocked seams and local bare repos only.

Key design points claimed: credential transport to git child processes only via `GIT_CONFIG_KEY/VALUE` env (never argv, never disk); post-clone scan destroys workdir and fails closed on any hit; push re-evaluates policy internally (caller reports never trusted); `--no-verify` on push against actor-controlled hooks; denylist `.github/workflows/` unconditional; redaction across HTTP error bodies; secret findings report SHA-256 fingerprints only.

## Custody decision

Single audit after phase 2: implementation does not change in phase 2 (evidence-only) and the audit itself wants the real credential-invariant evidence. Phase 2 is blocked on the user provisioning the fine-grained PAT.
