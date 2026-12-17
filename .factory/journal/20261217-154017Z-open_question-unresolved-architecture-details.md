---
type: open_question
created_at: 2026-12-17T15:40:17Z
author: shaper
tags: [open-questions, architecture]
related: []
supersedes: null
---

# Open architecture questions not yet decided

## Context

Many high-level decisions are validated, but several important details remain open and must not be treated as decided.

## Entry

Open questions include:

- exact event taxonomy and payload schemas;
- concrete correlation/causation conventions beyond the conceptual need;
- dead-letter/watchdog mechanics for semantic lack of progress;
- exact retry and idempotency design;
- actor catalog schema and capability model;
- concrete ACP feasibility and adapter behavior;
- GitHub credentials, permissions and actor identity enforcement;
- exact projection storage and query implementation;
- final project artifact paths beyond `.factory/journal/`;
- branching or configuration strategy for future workflow flavors;
- concrete technology stack for SDK, API, CLI and actors;
- deployment hardening beyond Docker Compose local.

## Implications

These topics require shaping in their own micro-pitches or follow-up rounds. No implementation should treat them as settled.

## Evidence

Explicit unresolved points across interrogation rounds.
