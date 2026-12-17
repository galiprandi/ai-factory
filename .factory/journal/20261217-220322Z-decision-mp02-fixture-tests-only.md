---
type: decision
created_at: 2026-12-17T22:03:22Z
author: shaper
tags: [mp02, events, cloudevents, contracts]
related: []
supersedes: null
---

# MP-02 validation is fixture tests only

## Context

The approved MP-02 boundary excludes the SDK and reusable event operations. A reusable validation library inside MP-02 would pull MP-03 scope forward.

## Entry

MP-02 executable validation must be local fixture validation/tests only. It must not expose a reusable runtime validation library or public validation API. MP-03 will implement the reusable SDK/core using the MP-02 contracts.

## Implications

The Builder may choose test mechanics, but the observable outcome is proof that valid fixtures pass and invalid fixtures fail. Any reusable SDK-like abstraction violates the approved boundary.

## Evidence

User selected `Solo fixtures/tests` in the final MP-02 validation round.
