---
type: decision
created_at: 2026-12-26T07:31:01Z
author: shaper
tags: [actor-lifecycle, observability, dashboard, reactor, event-driven]
related: [20261226-072806Z-decision-event-driven-reactor-vision.md]
supersedes: null
---

# Decision: actor instance lifecycle visibility

## Context

During shaping of the dynamic actor manifest, the user challenged the suggestion that ephemeral actors need not register themselves because registration noise could be excessive. The user's product vision includes a panel or dashboard where every actor instance can be seen appearing and disappearing, including short-lived task actors.

## Decision

1. **Actor instance lifecycle visibility is a product requirement**: ephemeral actors should be observable when they start and when they terminate. Their short lifetime does not make them less important to factory observability.
2. **Capability registration and instance lifecycle are distinct concerns**:
   - actor type capability registration describes what kind of work an actor implementation can do;
   - actor instance lifecycle events describe concrete births, executions, and terminations.
3. **Ephemeral instances should emit or be represented by lifecycle facts**: every concrete actor instance should have observable start and terminal-state information suitable for a live dashboard.
4. **The runtime/supervisor is the authoritative witness when needed**: an actor may announce itself, but it cannot reliably report crashes or forced termination. The dispatcher/runtime observing process or container state should publish or complete lifecycle facts when the actor cannot.
5. **Terminal states must distinguish meaning**: clean completion, clean shutdown, error exit, timeout, and inferred loss are different operational truths and should not be collapsed into one generic death event.

## Implications

A future factory dashboard should show both dimensions: the actor type/capability graph and the live population of concrete actor instances. Instance lifecycle events should include causal or job linkage so operators can understand not only that an actor existed, but also what work it was performing.

## Evidence

User correction during shaping on 2026-12-26: ephemeral actors should not be excluded from lifecycle visibility because the desired dashboard should show when an actor is born and disappears.
