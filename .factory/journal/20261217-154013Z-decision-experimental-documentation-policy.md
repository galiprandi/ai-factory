---
type: decision
created_at: 2026-12-17T15:40:13Z
author: shaper
tags: [documentation, journal, adr]
related: []
supersedes: null
---

# Experimental documentation policy

## Context

The factory is expected to iterate many times. Creating immutable ADRs too early would generate noise and repeated supersession.

## Entry

During the experimental phase, the factory does not create ADRs. The experiment journal is the continuous memory. At the end of the experimental iteration, the team will run a distillation round and create only necessary ADRs.

Layer 1 and `.agents` documentation must be written in English when such documentation is created or updated.

## Implications

The journal must capture decisions, hypotheses, evidence, corrections and learnings with enough fidelity to reconstruct context later.

## Evidence

Explicit user confirmation of ADR moratorium and English documentation requirement.
