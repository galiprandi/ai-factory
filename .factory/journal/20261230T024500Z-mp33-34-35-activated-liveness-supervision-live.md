# MP-33/34/35 activated in the running factory — supervision era begins

Post-merge activation sequence executed: main pulled (3ae71dc), validate.sh 624 tests green including offline suite, dispatcher restarted under watcher custody. Organic first validation: the restart interrupted a small merger verification job — mp35's reconciliation resumed it truthfully (`interrupted-job-resumed`, no zombie). mp34 heartbeat already publishing (`heartbeat-published` events on both bus and local file paths). mp33's bounded checkpoint retention active for all future jobs.

Liveness supervisor installed per mp34 runbook: systemd user unit `ai-factory-liveness-watch.service` (adapted WorkingDirectory/ExecStart for this checkout), enabled + active + linger. The factory's silence is now mechanically detectable with bounded staleness window (120s) and per-episode dedup intervention alerting. Detection-only by design — remediation stays human until the provisioner absorbs it.

The four-MP resilience batch is now: mp32 in post-correction pipeline (conflict corrected by MP-29 loop, awaiting merge), mp33+mp34+mp35 merged and active. mp35 merged via human risk-arbitration (PR #12, merge commit 3ae71dc) after no-go verification: 8 restart/replay regression tests, no local-state idempotence, no contract removal.
