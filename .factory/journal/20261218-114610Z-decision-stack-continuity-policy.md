---
type: decision
created_at: 2026-12-18T11:46:10Z
author: shaper
tags: [stack, policy, sdk]
related: [20261218-114552Z-decision-mp03-stack-python.md]
supersedes: null
---

# Stack continuity policy: existing repo language wins

## Context

During MP-03 round 1 the user initially selected TypeScript, then corrected to Python, and finally explained the underlying rule. This rule is durable beyond MP-03.

## Entry

When a repository already has an established implementation language, new work in that repository continues with that language. The user's default preference for greenfield work without an established stack is TypeScript.

The AI factory repository is already Python (MP-01/MP-02 tooling, pinned dependencies, validated venv), so MP-03 and later factory-core work stay in Python unless a future pitch explicitly proposes and justifies a change.

## Implications

Shapers must check the target repo's existing stack before proposing technology choices and must not frame language as an open question when the repo already settled it. TypeScript remains the default starting preference only for repos without an established implementation language.

## Evidence

User clarification in MP-03 interrogation round 1 follow-up.
