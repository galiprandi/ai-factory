---
type: decision
created_at: 2026-12-17T21:36:38Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 excludes real domain payload schemas

## Context

Defining the complete `pitch.approved` payload now would pull MP-05 semantic design into MP-02 and expand the pitch. Conversely, a contract with no executable validation target would be too abstract.

## Entry

MP-02 will validate the base envelope, registry mechanics, and payload-schema linkage using laboratory fixtures only. It will not define real domain event payload schemas such as `pitch.approved`.

## Implications

`pitch.approved` payload design remains part of MP-05 shaping. MP-02 must still prove validation mechanics through valid and invalid fixture cases.

## Evidence

User selected `Solo fixtures` in the second MP-02 validation round.
