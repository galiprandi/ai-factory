# Evidence: UI builder timeout at 3600s, contingency restart, re-dispatch with 7200s ceiling

## What happened

1. Attempt `4fe883bf-...-attempt-1-82dd3d28` (second re-dispatch generation of the
   Impeccable minimalist UI redesign) progressed healthily through the pass
   sequence: install + pass 1 init + pass 2 document + pass 3 critique + pass 4
   shape + pass 5 distill (major quiet-system rewrite) + pass 6 layout + pass 7
   typeset, each committed per-pass in the workdir clone.
2. At 23:05:18Z the runtime harness enforced `timeout_seconds=3600`
   (`job exceeded timeout_seconds=3600.0` in the checkpoint) and removed the
   container mid pass 8, with passes 8-12 (adapt, clarify, harden, audit,
   polish) unstarted. All pass work remains stranded in the retained workdir
   `.factory/dispatcher-state/stress-mobile/workdirs/4fe883bf-...-attempt-1-82dd3d28/`
   (branch commits up to `0f2c1a2` pass 7 typeset).
3. The dispatcher then spent 4+ minutes at ~62% CPU without completing the
   failure path for the 26 MB checkpoint (no `job-failed` log line, no I/O
   progress in `/proc/pid/io`). Rather than racing the unknown completion time
   against the 60s retry backoff, the operator chose the deterministic proven
   path: killed the dispatcher process (23:09:39Z); the watcher restarted it
   (~10s) with the reloaded catalog containing the builder-only
   `timeout_seconds` 3600 -> 7200 scaffold committed earlier the same evening.
4. As predicted by the registered reconciliation defect, startup emitted
   `interrupted-job-reconciled` against the already-resolved historical
   intervention `04d856a9-...`. Operator published resolution
   `6c125562-55ec-4400-a2d4-4f8496478ebb` (bus offset 255, 23:10:48Z) approving
   re-dispatch; dispatcher applied it (`redispatch_count: 3`) and launched
   attempt `...-attempt-1-18d6fac2` at 23:10:50Z.

## Verification of the new attempt

- Container `ai-factory-job-4fe883bf-...-attempt-1-18d6fac2`: `init=true`,
  `pids_limit=1024`, memory 2 GiB, image `ai-factory-goose-acp:1.64.0`
  (id `706715898cdc`, the node26+chromium baseline lineage; `/usr/bin/chromium`
  verified present inside the running container).
- Timeout in effect: 7200s (deadline ~01:10Z), since the dispatcher process
  reloaded the catalog at startup after the scaffold edit.

## Registered frictions surfaced by this episode

- Fixed 3600s builder timeout vs long multi-pass method workloads (already
  registered in the improvement backlog this session).
- Dispatcher failure-path serialization of very large checkpoints can stall
  the event loop for minutes at high CPU with no I/O progress; the failure
  record timing becomes nondeterministic and races the retry backoff. New
  friction, registered in `.factory/improvement-backlog.md`.
- Interrupted-generation reconciliation defect reconfirmed a second time.
