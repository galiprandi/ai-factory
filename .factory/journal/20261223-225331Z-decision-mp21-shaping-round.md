# MP-21 shaping decisions — crash resilience

User decisions and delegations (2026-12-23):

1. **Direction**: crash resilience as MP-21, over behavioral visibility (deferred to MP-22+).
2. **Scope: complete** — diagnose+fix the measured SIGKILL-after-completion retry waste, exercise crash-survival mid-chain with real fault injection, close measurement-coverage windows.
3. **Injection intensity delegated to shaper** with a critical design constraint (user): the factory will eventually run on varied infrastructure — k8s, Coolify, docker — so resilience must not couple to host-specific recovery mechanics.

## Shaper adjudication: injection method

Container/process-level violent kills, not host reboot. Rationale: in the target deployment infrastructures (k8s pod eviction, OOM kills, node drains, spot termination, container restarts) the realistic failure mode is precisely container/process death — host power loss is a bare-metal artifact that the target infrastructure abstracts away. Kill-level injection is therefore BOTH less disruptive AND more representative of the production failure taxonomy. Host reboot adds marginal evidence at high collateral cost (shared broker, operator workloads). Adjudicated: kill injection only, targeting the exact moments that matter (mid-session, post-session-pre-registration, mid-push, mid-merge).

## Architectural principle derived from user constraint

Recovery semantics must be built on portable primitives: the bus as system of record, persisted dispatcher state, idempotent re-execution, terminality checks against live GitHub state. Nothing in the resilience design may depend on host-specific features (systemd restart policies, host-local locking, machine identity) — because the factory's deployment target is infra-varied.
