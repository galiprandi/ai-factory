# MP-21 shaping decisions — crash resilience

User decisions and delegations (2026-12-23):

1. **Direction**: crash resilience as MP-21, over behavioral visibility (deferred to MP-22+).
2. **Scope: complete** — diagnose+fix the measured SIGKILL-after-completion retry waste, exercise crash-survival mid-chain with real fault injection, close measurement-coverage windows.
3. **Injection intensity delegated to shaper** with a critical design constraint (user): the factory will eventually run on varied infrastructure — k8s, Coolify, docker — so resilience must not couple to host-specific recovery mechanics.

## Shaper adjudication: injection method

Container/process-level violent kills, not host reboot. Rationale: in the target deployment infrastructures (k8s pod eviction, OOM kills, node drains, spot termination, container restarts) the realistic failure mode is precisely container/process death — host power loss is a bare-metal artifact that the target infrastructure abstracts away. Kill-level injection is therefore BOTH less disruptive AND more representative of the production failure taxonomy. Host reboot adds marginal evidence at high collateral cost (shared broker, operator workloads). Adjudicated: kill injection only, targeting the exact moments that matter (mid-session, post-session-pre-registration, mid-push, mid-merge).

## Architectural principle derived from user constraint

Recovery semantics must be built on portable primitives: the bus as system of record, persisted dispatcher state, idempotent re-execution, terminality checks against live GitHub state. Nothing in the resilience design may depend on host-specific features (systemd restart policies, host-local locking, machine identity) — because the factory's deployment target is infra-varied.

## Addendum: durability layering — disk vs bus (user question during build)

User asked why completion durability lands on disk rather than the event bus. Shaper answer journalized:

1. What exists at container death is raw session output, not yet a domain fact — `implementation.completed` can only be honestly emitted after delivery verification. The bus cannot carry what is not yet true.
2. Two distinct durability types: bus = domain facts (what happened, consumed downstream); disk = execution checkpoint (where work stopped, consumed by resume/retry). The checkpoint is job-private operational state, not contract material.
3. Empirical validation: disk-persisted dispatcher state survived the real power loss (dedup, attempt budgets intact after reboot).
4. HONEST TENSION for the infra-varied future: in k8s, pod-local disk is ephemeral (emptyDir dies with the pod). k8s-native deployment will need persistent volumes for checkpoints OR bus-based checkpointing — the user's intuition anticipates the correct evolution. Out of scope for MP-21 (whose tested failure modes are process/container death with persistent disk) but documented as design input for the k8s era.
