# Pitch: MP-21 — crash resilience: survive violent death mid-operation

## 1. Validated final objective

The factory survives violent process/container death at any point in the work lifecycle with bounded waste and zero corruption — measured empirically through deliberate kill injection on live chains — and the measured SIGKILL-after-completion retry waste is diagnosed and eliminated. Resilience is built on portable primitives only, infrastructure-agnostic by design.

## 2. Problem and evidence

MP-20 measured the defect live: builder and auditor containers completed their ACP sessions successfully (end_turn, usage captured) then died SIGKILL during teardown — the runtime treated completed work as failed and retried from zero, wasting 46% of the chain's tokens. Undiagnosed: post-power-loss host artifact or machinery regression. Additionally: power-loss mid-chain has never been exercised (the real event missed machinery by luck); mid-session kills leave consumption unmeasured; and the user-validated deployment target is varied infrastructure (k8s/Coolify/docker) where container death is the normal failure taxonomy. Round decisions journalized 2026-12-23.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **SIGKILL root cause diagnosis**: honest reproduction and diagnosis of why containers die after session completion. If a definitive root cause cannot be established, the report states what was ruled out and the residual uncertainty — but the durability fix below proceeds regardless because it is correct under any root cause.
2. **Completion durability fix**: session results (stop_reason, usage, delivery facts) become durable the moment they exist — before and independently of container teardown. Container death after successful capture must never invalidate completed work. Retry waste for post-completion death drops to zero by construction, verified in the injection evidence.
3. **Kill injection evidence**: controlled violent kills at the moments that matter, on real running chains: (a) mid-session, (b) post-session pre-registration, (c) mid-push/delivery window, (d) mid-merge arbitration. Per injection: exact recovery behavior documented — resumed vs retried vs escalated, waste bounded and measured, zero duplicate facts, zero double-merge, chain reaches honest terminal state.
4. **Portability verification**: the recovery semantics demonstrably use only portable primitives — bus as system of record, persisted dispatcher state, idempotent re-execution, live-GitHub terminality checks. Evidence review explicitly confirms zero host-specific coupling (no systemd reliance, no host identity dependence, no machine-local locking semantics).
5. **Measurement coverage improvement**: jobs dying mid-session now surface their partial usage honestly in consumption accounting — the invisible-consumption window documented in MP-20 is closed or honestly bounded.
6. **Regression discipline**: 457+ tests green; the MP-20 economics pipeline still reproduces byte-identical derivations.
7. README updated: crash recovery semantics, operator expectations after violent death.

## 4. High-level conceptual solution

Durability ordering is the core fix: capture results before teardown, treat the bus plus persisted state as the only truth, make re-execution idempotent so retry is safe even when uncertain. Kill injection converts crash survival from assumed to demonstrated.

## 5. Included scope

- Diagnosis, durability fix, injection harness/procedure, evidence, measurement coverage.
- Runtime/dispatcher changes strictly needed for crash semantics.
- Real chains as injection substrate (small real improvements, input pitches authored per established pattern).

## 6. No-gos

- No host-specific resilience mechanisms — nothing that would not survive deployment in a k8s pod.
- No behavioral visibility work (MP-22 territory) — this MP touches the stream only where measurement coverage requires.
- No unbounded retry — crash recovery respects existing budgets; exhaustion escalates, never loops.
- No forced outcomes — if a kill produces unrecoverable corruption, that is reported as the finding, not patched over.
- No deletion or rewriting of pre-failure evidence — the forensic trail of what happened before death is sacred.
- No optimization beyond crash semantics — this is not a performance MP.

## 7. Critical constraints

- Injection must never endanger the shared Redpanda broker or unrelated workloads: kills target factory processes/containers only.
- The injection harness itself must be honest violence — SIGKILL, not graceful termination.
- Duplicate-merge impossibility must be verified against live GitHub state, not assumed from local state.
- If diagnosis reveals the SIGKILL pattern was a post-power-loss host artifact that no longer reproduces, that is an honest finding — but the durability fix and injection evidence are still required (the failure mode exists regardless of what caused its first observation).

## 8. Builder freedoms

- Durability mechanism design; injection harness mechanics; chain sizing for injection substrate.
- Which existing robustness machinery (MP-18 correction B) is reused vs extended.
- Evidence organization; diagnosis methodology.

## 9. Rabbit holes and unknowns

- Root cause may be environmental (docker version drift, kernel, cgroup behavior post-reboot) and non-reproducible — hence the fix-before-cause design.
- Mid-push kill semantics depend on git/http boundary behavior — partial pushes are possible; the design must detect and reconcile, which may be genuinely hard.
- Injection timing precision is imperfect — kills land where they land; the report accounts actuals, not intentions.

## 10. Rejection criteria

Audit rejects if: any injection is graceful rather than violent; any duplicate fact or double-merge occurs in evidence without being reported as a defect; post-completion death still causes full retry waste; recovery semantics depend on host-specific mechanisms; the measurement coverage claim exceeds evidence; any chain ends in inconsistent state (bus vs projection vs GitHub) without detection.
