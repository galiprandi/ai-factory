# 2027-01-01 — Continuous operation directive: the factory never stops

User directive 04:20Z: "la fábrica no debe parar nunca". Operating consequence:
the backlog is fed continuously through shaped pitches — idle lane time is waste.

## Fed this session

1. Docs-03 RESHAPED (dropping the stale causal_truth item already fixed in PR #15) —
   Layer 1 alignment with split doc architecture. Fresh registration, no dependencies
   (docs-01/02 already merged).
2. Self-healing actor images pitch — pre-flight image validation + bounded rebuild,
   eliminating the twice-observed production stopper (silent image prune). The factory
   becomes self-healing regardless of what external cleanup prunes images.

## Backlog triage for next pitches (in order of resilience impact)

- Cancellation should auto-close delivery PRs (in improvement-backlog.md)
- Dedup-trap hypothesis — unconfirmed, needs investigation before shaping
- Reconcile-loop stalls vs queued-job distinction — monitor already patched locally;
  the deeper fix is factory-side visibility
