---
type: decision
created_at: 2026-12-17T21:47:32Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 uses strict envelope and payload validation

## Context

Immutable contract versions reduce the need for permissive evolution inside a version. Permitting unknown fields could hide typos or silently drop meaningful data.

## Entry

MP-02 contract validation must reject unknown top-level CloudEvent attributes outside the approved contract and unknown payload fields outside the payload schema.

## Implications

Adding any new envelope extension or payload field requires an explicit contract/version change. Strictness is part of the factory contract, not merely a validator configuration detail.

## Evidence

User selected `Estricto total` in the third MP-02 validation round.
