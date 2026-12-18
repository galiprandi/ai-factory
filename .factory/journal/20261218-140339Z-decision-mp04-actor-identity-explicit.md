---
type: decision
created_at: 2026-12-18T14:03:39Z
author: shaper
tags: [mp04, cli, events]
related: []
supersedes: null
---

# MP-04 actor identity: explicit per invocation or env, never implicit

## Context

Manual actors must emit traceable facts with correct `actor` identity. The user delegated the mechanism to Shaper judgment.

## Entry

The CLI resolves actor identity from an explicit `--actor` flag, falling back to the `AI_FACTORY_ACTOR` environment variable; the flag wins when both exist. If neither is present, publish fails clearly. There is no hidden default identity. The CLI composes the full URN prefix (`urn:ai-factory:actor:`) so users provide only the suffix.

## Implications

Every published manual fact carries an explicit, visible accountable actor. Convenience does not weaken traceability.

## Evidence

User delegation in MP-04 interrogation round 1; Shaper judgment recorded here as the binding decision.
