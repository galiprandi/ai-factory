---
type: decision
created_at: 2026-12-26T11:49:26Z
author: shaper
tags: [control-plane, provisioner, actor-registry, secrets-broker, architecture-vision]
related: [20261226-072806Z-decision-event-driven-reactor-vision.md, 20261226-073559Z-decision-factory-graph-dashboard-vision.md]
supersedes: null
---

# Decision input: control-plane provisioning and credential-broker vision

## User direction under shaping

The user proposed evolving the current dispatcher — today a core service that consumes bus triggers and launches ephemeral containerized actors — toward a broader factory control-plane/resource-manager role. In that vision it can provision and deprovision permanent actors, expose installed/available resources, manage dynamic factory components across Docker/Coolify/Kubernetes, and eventually manage a gallery/registry of actor assets.

The user clarified the intended actor concept: an actor, permanent or ephemeral, is a service connected to the bus that reacts to specific events and performs the task for which it was designed. Ephemerality is an instance lifecycle property, not a different kind of actor.

## Registry and architecture governance

The user imagines a large catalog of actor assets created by a community or repository. The factory architect is solely responsible for evaluating and enabling which catalog assets are available in a particular factory flavor. The factory authors define only the contract an asset must satisfy to be valid.

This implies a vocabulary distinction worth preserving:

- **asset**: versioned package/image plus declared contract metadata in a registry;
- **enabled actor type**: an asset approved by the architect for a particular factory topology;
- **actor instance**: an actual service connected to the bus, ephemeral or permanent.

Contract validity and architectural enablement must remain distinct: valid does not mean trusted or enabled.

## Security direction under shaping

The user views the control-plane service as a deliberate single sensitive surface: it is the only component with access to sensitive secrets and infrastructure, inside an otherwise isolated factory environment. This centralization can simplify protection, but it also makes the control plane bootstrap-critical and high-value. It should not become self-referentially dependent on a secrets service it can itself destroy.

A future credential-broker actor/service is a natural part of this vision, but it should be treated as root/bootstrap infrastructure. Dynamic actors ideally receive scoped short-lived credentials or use mediated operations rather than raw secrets.

## Shaper interpretation

This is not an approved implementation pitch yet. The narrow open design question is not whether both scheduler and provisioner use containers — they can — but how lifecycle invariants differ: ephemeral jobs are bounded work executions, while permanent actors require desired-state reconciliation, health supervision, upgrade/uninstall policy, network exposure, and stronger lifecycle audit.
