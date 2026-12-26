# Findings: stress round first cascade — the collision storm

## Context

First sustained-operation stress test: 10 mobile-feature submissions enqueued at once against galiprandi/sudoku. Goose harness all roles. Dispatcher serial by design. This entry captures mid-round findings; the round continues with operator-paced re-entries.

## What happened (evidence: dispatcher log, bus, GitHub)

1. **All 10 gatekeeper verdicts in ~6 minutes** (~25s each with goose): 8 buildable, 2 correctly not-buildable for absent dependencies (02 difficulty-selection, 09 statistics). 08-hints passed despite depending on the generator — gatekeeper judged existing solution logic sufficient: judgment variance visible live.
2. **Serial processing is per-stage, not per-chain**: bus-order consumption means all gatekeepers run first, then all builders, then all audits, then all mergers. Builds never interleave with their own audit/merge completion.
3. **Six+ builders all branched from the same stale main** because nothing merges until the build stage ends. Everything touching the same files (app.js/index.html) collided downstream.
4. **Merges: 2 clean, then the wall**. PR #28 (generator — deliberately scoped as pure new module, no overlap) and #29 (pad) merged automatically. PR #30 (highlighting) and #31 (undo) hit HTTP 405 merge conflicts. The merger treats 405 as generic failure: retry against the same immutable reality — hopeless retries burning budget.
5. **Recovery validated in anger**: the dispatcher died violently mid-build (~02:15, cause unknown, no error in log) and the same job survived TWO consecutive violent deaths (the second caused by operator error during manual restart — wrong --start-at-end flag, then self-matching pkill). interrupted-job-resumed engaged both times; the chain completed. MP-21 machinery works in production, not just injection.
6. **Operator restart is dangerous manual work**: start-at-end nearly skipped pending audit events; pkill self-matched. Restart needs runbook/tooling — candidate process improvement.

## Design findings (the yield)

F1. **No semantic merge-conflict handling**: correction cycles exist for audit rejection but not for integration conflicts. The correct response — rebuild the feature on top of moved main — has no machine path. This is THE major gap exposed.
F2. **Intake assumes independent work items**: dependent work requires operator pacing or in-flight-awareness at the gatekeeper (candidate MP: gatekeeper consults projection of in-flight chains — MP-24 substrate reuse).
F3. **Per-stage seriality amplifies collisions**: merge latency after build is the collision window widener. A per-chain pipeline interleaving would shrink it but not eliminate it — same-repo concurrency is inherent to parallel-intent work on shared files.
F4. **Audit verdicts 8/8 pass under stress** — consistent with MP-23's shadow finding (rigor genuine but non-discriminative on well-formed feature code); sustained-rigor question remains open.
5. Deploy pipeline validated under repetition: both merges auto-deployed green behind validation gate; game evolving live at the public URL.

## Operator decisions journalized

- Hands-off policy held: no chain-level intervention; machinery behavior observed unperturbed.
- Pending: operator-paced re-entry of 02/09 and conflicted features once the cascade settles, one at a time, after each merge lands.
