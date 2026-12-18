---
type: decision
created_at: 2026-12-18T11:45:52Z
author: shaper
tags: [mp03, sdk, events]
related: []
supersedes: null
---

# MP-03 SDK v1 stack is Python in this repository

## Context

The concrete technology stack for SDK, API, CLI and actors was an explicit open architecture question. Python was already validated operationally in MP-01 and MP-02, but the user initially selected TypeScript in round 1 and immediately corrected the answer before any implementation or pitch approval.

## Entry

MP-03 SDK v1 is implemented in Python inside this repository, continuing the pinned toolchain validated in MP-01/MP-02. This does not prohibit future SDKs in other languages because the event contract is language-neutral.

## Implications

No Node/TypeScript toolchain is introduced in MP-03. The Python implementation must not bypass the language-neutral contract artifacts.

## Evidence

User correction in MP-03 interrogation round 1: Python is the real choice, superseding the initial TypeScript selection before it was recorded as a decision.
