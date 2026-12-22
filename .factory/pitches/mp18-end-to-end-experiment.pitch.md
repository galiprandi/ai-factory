# Pitch: MP-18 — end-to-end self-experiment: sustained autonomous operation

## 1. Validated final objective

The factory runs sustained autonomous operation over the Sudoku product: a series of real increments flowing through the complete lifecycle — pitch approval, build, semantic audit, repo CI, risk-arbitrated merge — with human participation limited to pitch approval and intervention resolution, after correcting the two known prerequisite defects. The experiment produces an honest account of what autonomous operation actually looks like: what converged, what corrected, what escalated, what broke.

## 2. Problem and evidence

Every lifecycle stage is individually proven, but the factory has never operated in regime. Two known defects block honest sustained operation: the adapter's check consumption cannot work with the sanctioned credential (checks-API PAT limitation, journalized with resolution path), and the F3 robustness defects (dedup gaps under dispatcher restarts/consumer-group hopping, missing already-merged terminality) produce escalation spam. Round decisions journalized (2026-12-22): target is sustained sudoku operation, corrections fold into this pitch, no explicit cost cap.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Correction A — workflow-runs check consumption**: the adapter's check reading is re-implemented over the Actions workflow-runs API (status/conclusion per head commit, job logs for failure output). Conservative degradation unchanged: missing/pending/ambiguous = never mergeable. Live-verified with the real PAT against real CI — the exact operation that 403s today.
2. **Correction B — dispatch robustness**: dedup survives dispatcher restarts and consumer-group identity changes (no re-processing of already-processed events); escalation publications are idempotent per chain; the merger gains already-merged terminality (never arbitrates or escalates for already-integrated work). Regression evidence replaying the F3 scenario.
3. **Sustained operation experiment**: a series of at least 3 real sudoku increments (shaper-authored pitches, approved through the real CLI path) flow through the complete automated lifecycle. The human role during the experiment is exactly: approve pitches, resolve escalations. Everything else is the factory.
4. **In-regime evidence**: for each increment — the causal chain on the bus from pitch to merge (or honest terminal state), merge commits on main, any correction cycles or escalations that occurred captured with their resolution.
5. **Experiment account**: a distilled honest report artifact — what converged without intervention, what corrected and how, what escalated and why, what defects or surprises surfaced in regime. Bus-derived, cross-checked.
6. **Projection coherence**: the MP-07 work projection reflects the true final state of every experimental chain — no phantom states, no lost causality.
7. README documents the corrections and the experiment reproduction.

## 4. High-level conceptual solution

Not new machinery — hardened machinery observed in regime. The experiment is the validation instrument itself: the factory operating as designed, over real work, long enough for reality to contradict its assumptions if they are wrong.

## 5. Included scope

- Both corrections with regression evidence.
- The experiment series, pitches, operation, evidence capture, account artifact.
- Any in-regime defect corrections that are integration-critical (documented, bounded).

## 6. No-gos

- No self-modification of the factory repository — MP-19+.
- No new actors, no new event types, no contract mutations.
- No human bottleneck introduction — the human role is exactly approval + intervention resolution.
- No forced or simulated experiment outcomes — the account reports what actually happens, including boring success.
- No scope expansion into progress supervision, dashboards, or UI.
- No mutation of MP-01–17 audited behavior beyond the two sanctioned corrections and integration-critical defect fixes.
- No credentials in evidence; no parallel job execution.

## 7. Critical constraints

- Correction A must be live-verified with the real PAT, not mocked — the original defect was exactly a mock-live divergence.
- Escalations during the experiment must each be exactly-once per chain — duplicates are regression evidence of failure.
- The experiment account must not cherry-pick: every chain started is accounted for.
- If in-regime operation surfaces new defects, they are corrected within this pitch only when integration-critical; everything else is journalized for future rounds.

## 8. Builder freedoms

- Workflow-runs API consumption details within conservative degradation rules.
- Dedup/terminality implementation mechanics.
- Experiment harness and capture organization.
- Increment pitch series content (shaper-authored but builder may propose candidates).
- Report format.

## 9. Rabbit holes and unknowns

- Sustained operation is precisely where unknown unknowns live — agent behavior variance, API rate limits, CI flakiness, timing races. The experiment's job is to surface them; the pitch tolerates them as findings, not failures, unless they falsify machinery correctness.
- Wall-clock time: a 3+ increment series with real agent work spans hours of machine time — pacing and serialization are part of the experiment, not a defect.

## 10. Rejection criteria

Audit rejects if: check consumption remains check-runs-based or unverifiable with the real PAT; escalation duplicates appear in regime; the merger processes already-merged work; any experiment chain is unaccounted for or its evidence fabricated; the projection contradicts bus reality; corrections exceed the two sanctioned items without journalized justification.
