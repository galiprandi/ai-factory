# Pitch: factory liveness heartbeat — silence must be detectable, not invisible

## 1. Validated final objective

Factory silence is mechanically detectable: a persistent heartbeat signal exists whose absence within a bounded window is itself observable evidence of factory death, and an operator-facing alert path fires when the factory goes silent — before a human happens to notice hours later.

## 2. Problem and evidence

On 2026-12-28 the dispatcher wedged at 17:19Z and the factory was dead for 5.5 hours while the process appeared alive; discovery was accidental (user asking). The systemd watcher guarantees process existence, not progress — the custody gap is liveness, and it is independent of the wedging cause: ANY future wedge, deadlock, or silent stall reproduces invisible death. Evidence: `.factory/journal/20261228T225600Z-evidence-serialization-stall-factory-blocking-5h.md` (secondary defect section). MP-30 will eventually subsume supervision into the provisioner, but the risk exists TODAY and MP-30 itself is exactly the kind of long build whose failure modes need visibility.

## 3. Appetite: scope budget

Small: a heartbeat emitter in the dispatcher plus a supervision loop with an alert path. No dashboard, no UI.

## 4. High-level conceptual solution

Two halves, deliberately simple:

1. **Heartbeat emission**: the dispatcher periodically emits a lightweight heartbeat — both to the bus (contract-valid, replay-derived truth) and to a local state file (survives bus-independent failure modes). Heartbeat includes liveness-relevant facts: last consumed offset/time, active job id if any, jobs completed in window.
2. **Supervision**: a persistent watcher (same systemd custody pattern as existing scaffolds) checks heartbeat freshness on a bounded window; on staleness it alerts the operator through the existing human-intervention channel (a contract-valid intervention request is the truthful factory-native alert path) and optionally local notify mechanisms as builder freedom.

This MP deliberately does NOT auto-restart or auto-kill anything: detection and alerting only — remediation stays human until the provisioner exists.

## 5. Included scope

- Dispatcher heartbeat emission with regression coverage (heartbeat emitted in idle and busy states; cadence bounded).
- Heartbeat event contract + schema + fixtures (bus variant).
- Supervision watcher script + systemd unit template documented in repo (operator installs/enables — custody of the bootstrap root stays with the operator by design).
- Alert publication through human-intervention contract with dedup semantics (no alert storms: one alert per silence episode).
- `validate.sh` green.

## 6. No-gos

- No automatic restart/kill/remediation actions — detection and alert only.
- No dashboard/visual UI work.
- No provisioner overlap: this is tactical supervision, not desired-state reconciliation.
- No changes to job execution, retry, or escalation semantics.

## 7. Critical constraints

- Heartbeat must distinguish "no work" (healthy idle) from "no progress" (wedged): an idle factory heartbeats normally.
- The supervision signal must not depend solely on the bus path it monitors — hence the dual emission (bus + local file).
- Alert dedup: exactly one intervention per silence episode; recovery detection emits a followup resolution note or closure signal.

## 8. Builder freedoms

- Heartbeat cadence and staleness window within reason (seconds-to-minutes, not hours).
- Exact supervision implementation (shell/python, systemd unit shape).
- Additional alert channels beyond the intervention contract (e.g. local notification) — optional.

## 9. Explicit rejection criteria

Reject if: heartbeat stops when the factory is idle-but-healthy; alert storms are possible; any automatic remediation is introduced; the bus-only single-path dependency exists (no local fallback); validate.sh is not green.

## 10. Empirical done criteria

1. Test: heartbeat emission continues across idle periods and during job execution, within bounded cadence.
2. Test/demonstration: simulated silence (heartbeat stopped) produces exactly one intervention request within the bounded window.
3. Evidence: supervision artifact (script + unit) documented and present; operator enablement steps in README.
4. `validate.sh` green including offline suite.

## 11. Shaper recommendation: BET

Cheap insurance against the exact failure mode that already cost a silent night. Small, independent, no overlap with in-flight work; will be absorbed gracefully by MP-30 supervision later.
