---
type: decision
created_at: 2026-12-26T07:28:06Z
author: shaper
tags: [reactor, event-driven, actor-manifest, dependencies, architecture-vision]
related: [20261226-043507Z-findings-stress-mobile-round-1.md, 20261226-stress-recovery-operator-decisions.md]
supersedes: null
---

# Decision: event-driven Reactor vision and dynamic factory manifest

## Context

While shaping dependency-aware work release after the stress round, the user expanded the idea beyond a narrow dependency valve. The desired direction is a general event-driven automation capability inside the factory, plus a future dynamic manifest of actors, capabilities, and architecture. This entry preserves the conceptual decisions before implementation shaping begins.

## Validated ideas

1. **General Reactor, not a one-off dependency valve**: the new actor should be designed as a deterministic event-driven automation engine. Work dependency release is only its first concrete use case.
2. **Declarative rules**: automation is expressed as versioned declarative rules, not arbitrary user code. Initial triggers are single events and conjunctive event sets; richer forms such as alternatives, sequences, and timeouts belong to later evolution.
3. **Dependency declarations compile into rules**: a PM should declare "B depends on A" through a work-facing interface. The system compiles that declaration into the underlying automation rule; manual rule authorship is an advanced capability, not the normal dependency workflow.
4. **Historical satisfaction counts**: if a required event already happened before the dependent work is registered, the dependency is born satisfied and can trigger immediately. Missing events are awaited through live bus consumption.
5. **External effects are delegated through events**: the Reactor should not call webhooks or notification systems directly. It should emit semantic intent events such as notification or webhook requests, and specialized connector actors should execute those side effects. This preserves auditability, retryability, and loose coupling.
6. **Event emission may become user-selectable within factory-supported types**: a future UI can present valid event types from the factory manifest instead of requiring users to know event names. Detailed authority and impersonation concerns are deliberately deferred while the factory remains under full operator control, but they remain known future design constraints.
7. **Actors should self-describe**: future actors connecting to the factory should declare identity, version, human-readable description, consumed events, emitted events, capabilities, and configuration requirements.
8. **Dynamic factory manifest**: actor declarations should feed a live manifest of factory capabilities and architecture. This manifest can power validation, actor selection, UI pickers, and architecture visualization.
9. **Actor gallery vision**: the long-term product direction includes a gallery from which a factory architect can select actors, compose a factory topology, and detect broken paths before or during operation.
10. **Lifecycle truth requires supervision**: actors may publish registration events at startup and stopped events during clean shutdown, but they cannot reliably report their own crash. Heartbeats plus TTL-based inference, or runtime/container supervision, are required to distinguish clean shutdowns from inferred loss.
11. **Declared is not automatically true**: future actor manifests are claims. The factory should eventually verify them through contract checks, probes, or observed behavior rather than trusting declarations blindly.

## Initial implementation boundary

The first implementation should remain narrow even though the design is general: deterministic Reactor skeleton, declarative rule representation, historical plus live dependency satisfaction, and one internal action that publishes an intake submission. Broader action types, UI selection, dynamic capability validation, actor gallery, and architecture graph validation are future increments.

## Implications

This vision positions the Reactor as factory control-plane infrastructure rather than a feature-specific workaround. It also connects the stress-round dependency need with the longer-term goal of a composable, observable, dynamically configurable factory.

## Evidence

User shaping conversation on 2026-12-26, including explicit validation of generalized event-driven actions, semantic event-mediated external effects, actor self-description, dynamic capability manifest, actor gallery, heartbeat-based lifecycle detection, and the request to preserve these ideas in the journal.
