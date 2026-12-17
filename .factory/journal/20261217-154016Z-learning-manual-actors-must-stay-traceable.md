---
type: learning
created_at: 2026-12-17T15:40:16Z
author: shaper
tags: [manual-actors, traceability, learning]
related: []
supersedes: null
---

# Manual actors must remain inside the event trace

## Context

Before automated actors exist, humans may need to perform Builder, Auditor, Validator or Merger work manually.

## Entry

Manual work must not happen invisibly outside the bus. A human acting as an actor must use the event tooling to emit the same facts the future automated actor would emit.

## Implications

The walking skeleton should validate event contracts before investing in autonomous agents. If manual work bypasses the bus, the experiment does not validate traceability or orchestration.

## Evidence

User approved the idea of manual actors mediated by event CLI/tooling.
