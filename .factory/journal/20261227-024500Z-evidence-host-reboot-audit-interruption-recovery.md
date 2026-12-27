---
type: evidence
created_at: 2026-12-27T02:45:00Z
author: operator
tags: [host-reboot, recovery, audit-interruption, watcher-friction, mp30-validation]
related: [20261227-013500Z-decision-impeccable-recovery-and-mp30-bet.md]
---

# Evidence: host reboot killed the recovery-chain audit; automatic re-launch after restart

## Timeline

1. 01:41:52Z: recovery integration builder succeeded; PR #44 open with green
   CI; `implementation.completed.v2` on the bus; auditor attempt 1 launched.
2. ~02:00Z: the host rebooted (uptime evidence: boot 2026-12-27 02:00). DNS
   resolution failures for `lenovo.local` appear in the dispatcher log
   immediately before the reboot boundary. The dispatcher, the watcher, and
   the in-flight auditor container all died mid-session (checkpoint frozen at
   `acp-session-progress`).
3. The watcher did not return after the reboot: it was a transient systemd
   user unit, and transient units do not survive reboots even with lingering
   enabled. Registered as a custody friction.
4. 02:40Z: operator detected the dead factory while monitoring. Kafka/Coolify
   infrastructure was already healthy (bus replay intact, 260 documents).
5. 02:41Z: watcher relaunched manually; dispatcher restarted; the interrupted
   audit record was retried automatically as attempt 2 against the correct
   audited commit `4e56401a7f6303413e29c5ff3cb29c7725e39da6` — no manual
   intervention resolution was needed because this record had no prior
   escalation attached. Bus truth preserved end-to-end.

## Why this validates MP-30

This episode is exactly the custody class the factory provisioner vision
addresses: core factory processes die with the host and nobody brings them
back. The reboot also confirms the bootstrap-root analysis in the MP-30
pitch: supervision chains always terminate at host/systemd level, and that
root must be deliberately owned rather than accidentally absent (as happened
here with the transient watcher unit).
