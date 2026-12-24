# Closure: MP-21 crash resilience — audit PASS

## Verdict

Independent re-audit PASS (`.factory/journal/20261224-005353Z-audit-mp21-reaudit.md`). All 7 section-3 behaviors satisfied; the decisive rejection criterion closed architecturally and empirically.

## What MP-21 establishes

1. **Root cause confirmed**: the post-completion SIGKILL waste was self-inflicted ACP transport teardown escalation (0.5s shutdown window), not host/power-loss artifact. Measured mystery solved by reproduction.
2. **Durability by construction**: session results durable the instant they exist; post-completion death causes zero retry waste uniformly across builder/auditor/merger lifecycles — verified by violent SIGKILL injection on live chains (exp06, four kill moments) and harness-level injection for the correction round.
3. **Crash survival demonstrated, not believed**: kills at mid-session, post-session pre-registration, mid-push, mid-merge — every chain reached honest terminal state, zero duplicate facts, zero double-merge verified against live GitHub.
4. **Portability**: recovery semantics use only portable primitives (bus, persisted state, idempotent re-execution, live-GitHub terminality) — honest bound: verified on local Linux/Docker, not yet on k8s/Coolify.

## Arc of the round — meta-lessons

- Two builder deaths in two MPs made construction-layer fragility the empirically dominant failure mode of the experiment itself; checkpoint discipline (born in MP-20's power loss) proved its worth twice more.
- The first audit's REJECT was correct: partial coverage dressed as a disclosed limitation still violated the pitch's "by construction" letter. Custody held the line.
- The correction round's finalization hit the push-target defect (origin/penguin vs origin/main) — recovered immediately; noted as process friction, not machinery defect.

## Follow-ups journalized

- k8s-native checkpoint durability (emptyDir ephemerality — bus-based checkpointing or PVs) for the infra-varied future.
- Death before first usage update remains unmeasured consumption (fundamental limit).
- Behavioral visibility remains the MP-22 candidate.
