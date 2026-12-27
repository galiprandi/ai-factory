---
type: evidence
created_at: 2026-12-27T11:20:00Z
author: operator
tags: [shaping-defect, recovery, audit-integrity, custody, impeccable-ui]
related: [20261227-013500Z-decision-impeccable-recovery-and-mp30-bet.md, 20261227-024500Z-evidence-host-reboot-audit-interruption-recovery.md]
---

# Evidence: v1 recovery pitch was a shaping defect; audit integrity held; v2 resubmitted

## What happened

1. The post-reboot audit (attempt 2) completed and correctly REJECTED the
   recovery integration: pitch step 3 demanded verification of warm-paper
   `#f1f0ec`, but the audited commit implements cool neutrals (`--page:
   #eef0f3`, accent `#38648f`) documented in the branch's final DESIGN.md.
2. The correction builder then escalated (intervention `b3326d76`) after
   independently finding the same contradiction: it could not simultaneously
   "not change anything" and satisfy a verification against a palette the
   final work does not contain.
3. Root cause is a SHAPING defect in the v1 micro-pitch, written by the
   operator: verification criteria were copied from the pass-5 distill pass-log
   entry (warm paper `#f1f0ec`) instead of the actual final state of the work.
   The Impeccable method legitimately evolves the design across passes; the
   final DESIGN.md (refreshed in pass 12) is the sole authority on the intended
   design. The operator verified `validate.sh` but never verified the hex
   claims against the final artifact before writing them into a binding pitch.
4. The system worked exactly as designed: independent audit caught the defect,
   the correction builder refused to improvise through a contradiction, and
   escalation surfaced it. Rejection of a wrong pitch is audit success, not
   chain failure.
5. Resolution `62eb379e` (offset 262) abandoned the correction chain per the
   factory's own anticipated path ("abandon and resubmit sharper work as a new
   causally linked intake submission"). Corrected v2 pitch verifies against the
   final DESIGN.md as sole authority; v2 intake `4879b840` published at offset
   263, causally linked (correlation `ac208b3a`, causation `62eb379e`).

## Custody improvements in the same session

- The dispatcher watcher is now a persistent systemd user unit
  (`ai-factory-dispatcher-watch.service`, enabled, Restart=always) replacing
  the transient unit that did not survive the host reboot. Linger is enabled,
  so the factory now survives reboots at the bootstrap-root level.
- Operator error documented: `pkill -f` with a pattern present in the invoking
  command line kills the operator's own shell; do not use self-matching pkill
  patterns in operational procedures.

## Shaping discipline lesson (registered friction)

When writing verification criteria for recovered/evolved work, verify claims
against the final artifact state, never against intermediate method-pass
descriptions. Multi-pass methods are designed to evolve away from intermediate
states; intermediate descriptions are history, not specification.
