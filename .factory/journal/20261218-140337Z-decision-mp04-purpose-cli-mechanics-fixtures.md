---
type: decision
created_at: 2026-12-18T14:03:37Z
author: shaper
tags: [mp04, cli, events]
related: []
supersedes: null
---

# MP-04 purpose: generic event CLI mechanics proven with fixtures

## Context

Shaping MP-04 surfaced a structural tension: the decomposition map places the CLI before MP-05, but no real domain event types are registered yet — only the non-operational fixture type. A CLI today can therefore only prove mechanics, not real factory work.

## Entry

MP-04 is a generic event CLI over the SDK — validate/publish of JSON event documents with manual actor identity — proven only with the fixture type. Real domain events arrive in MP-05+ without requiring CLI changes. The decomposition order is preserved, with the explicit understanding that MP-04 validates tooling mechanics, not factory workflows.

## Implications

The CLI must be domain-agnostic: it cannot hardcode fixture knowledge, and it must not need modification when real event types are registered later.

## Evidence

User answer in MP-04 interrogation round 1.
