---
type: decision
created_at: 2026-12-18T14:06:11Z
author: shaper
tags: [mp04, cli, events]
related: []
supersedes: null
---

# MP-04 read semantics: tail last N, read-only, no follow mode

## Context

The user delegated read semantics to Shaper judgment. Follow/streaming mode is useful for live observation but adds continuous-consumer complexity and testing surface that belongs to the actor runtime, not manual inspection.

## Entry

The CLI read command tails the last N messages from an approved factory topic using manual partition assignment: no consumer groups, no offset commits, no follow/streaming mode. Re-running the command is how a manual actor refreshes its view in MP-04.

## Implications

Reading is always side-effect-free on the broker beyond the fetch itself. All three approved factory topics are readable; unrelated topics remain unreachable through the CLI.

## Evidence

User delegation in MP-04 interrogation round 2; Shaper judgment recorded here as the binding decision.
