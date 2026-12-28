# 2026-12-28T22:56Z — Evidence: serialization stall defect becomes factory-blocking for 5.5 hours

## What happened

Third and worst manifestation of the registered large-checkpoint serialization defect:

- Chrome MP v2 builder (job `c23c54e4`) launched 15:09:41Z, worked until ~15:46Z (workdir mtime).
- Builder timeout (7200s) fired ~17:09Z; failure path began serializing a **37.2 MB checkpoint** (written 17:11Z).
- Dispatcher then wedged: last log write 17:19Z, process alive but mute for **5.5+ hours** at ~21% continuous CPU, zero bus events published since 15:09:41Z.
- No escalation, no failure event, no retry — the factory was silently dead while appearing process-alive. The watcher only guards process death, not liveness/progress.
- Operator kill at 22:55Z; watcher restarted the dispatcher in ~10s; interrupted job reconciled and immediately re-launched as a new attempt at 22:55:36Z. Builder redoing work factory-natively (~37 minutes of progress lost, acceptable cost for a focused MP).

## Why this changes priority

Previous manifestations were minutes-scale nondeterministic delays in the failure path. This one was **indefinite wedging**: the serialization (or surrounding failure-path work) never completed. Combined with the 532 GB cumulative write_bytes on the process, the failure path for large sessions is not merely slow but pathological. The improvement session for bounded/streamed job-log serialization + checkpoint size caps is now factory-critical, not ergonomic.

## Secondary defect surfaced

**Liveness gap in custody**: the systemd watcher guarantees process existence, not progress. A wedged-but-alive dispatcher defeats the custody scaffold completely. Factory silence detection (no events/job progress within bounded windows) is required — reinforces MP-30's health/inventory direction and belongs in the provisioner's supervision semantics, or as a tactical heartbeat watchdog before it.

## Evidence pointers

- Checkpoint: `.factory/dispatcher-state/stress-mobile/job-logs/c23c54e4-6235-4e04-a834-ecb6f53e599f-attempt-1-f738b72a.checkpoint.json` (37.2 MB, mtime 17:11Z)
- Dispatcher log silence: last write 17:19Z until operator kill 22:55Z
- Bus: zero events between 15:09:41Z and the recovery redispatch
