---
type: decision
created_at: 2026-12-17T15:40:10Z
author: shaper
tags: [runtime, actors, infrastructure]
related: []
supersedes: null
---

# Runtime and infrastructure model

## Context

Actors need to wake when relevant events arrive without forcing every actor to be a permanently running service.

## Entry

The conceptual runtime model is hybrid: an Actor Catalog declares available actors and capabilities; an Actor Launcher or Dispatcher reacts to relevant events; AI agents run as ephemeral isolated jobs; deterministic system actors that correlate state may run persistently.

Builder and Auditor containers should be minimal and may run Devin or OpenCode. ACP is strongly preferred because it provides a uniform interface and makes harness swapping easier, with prompt mode as fallback.

V1 requires actor identity in events, but not full enterprise-grade cryptographic identity. Idempotency basics are required.

## Implications

The runtime design must separate actor definition, dispatch and execution isolation. ACP feasibility remains to be validated.

## Evidence

User approved the hybrid runtime model and clarified the Devin/OpenCode plus ACP preference.
