---
type: decision
created_at: 2026-12-27T01:35:00Z
author: operator
tags: [recovery, impeccable-ui, mp30, provisioner, timeout, free-tier-latency]
related: [20261226-231200Z-evidence-ui-builder-timeout-and-7200s-redispatch.md]
---

# Decision: Impeccable work recovery path + MP-30 bet + timeout root-cause framing

## User direction

The user judged the repeated builder timeouts a consequence of using free-tier
models on heavy multi-pass workloads — a test-environment artifact that should
not occur in production — and explicitly authorized autonomous recovery of the
finished work. The user approved MP-30 (factory provisioner) as a BET.

## What happened

1. Attempt `18d6fac2` completed all 12 Impeccable passes (~100 minutes) but the
   7200s timeout killed the session during final delivery, before push/PR/
   completion. Nothing reached the remote. Operator contained the automatic
   retry (which would have burned a full 2h+ redo) by restarting the dispatcher
   into the reconcile-escalate path; the job is escalated, no compute running.
2. Recovery executed: the stranded branch (14 commits, 100% authored by
   `ai-factory-builder`, base `cb298da` == current main, `validate.sh`
   independently re-verified green) was mechanically pushed to
   `galiprandi/sudoku` as `ai-factory/recovery-4fe883bf-impeccable`. Zero
   operator authorship; this is artifact recovery, not a manual fix.
3. Micro-pitch `sudoku-impeccable-recovery-integration.pitch.md` shaped: an
   integrating builder merges the recovery branch into its own delivery branch,
   verifies, opens the PR with recovery disclosure, and completes honestly —
   the `implementation.completed` claim is truthful because the integrating
   builder genuinely verifies and claims the delivery. Audit and merge follow
   the unchanged chain. No factory truth is fabricated.
4. Intake submission `ac208b3a-e98f-48c7-9400-2126064a7c66` published at bus
   offset 256.

## Sequencing

The escalated original UI job is superseded by this recovery chain. MP-29
(user-approved, pending since MP-28 merged) and MP-30 (freshly approved) queue
behind the recovery per the user's standing ordering. Registered frictions
covering this episode: flat timeout vs multi-pass workloads, failure-path
serialization stall (now confirmed worse at 2h sessions), reconciliation defect
(fired a third time), and the absence of timeout-resumable delivery — the
systemic lesson is that pitch design must assume infrastructure interruption
and deliver incrementally.
