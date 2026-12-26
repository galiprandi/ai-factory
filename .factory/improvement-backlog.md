# Improvement backlog

This is the curated register of frictions, defects, and improvement opportunities observed while operating the factory. It is not implementation work and not a substitute for approved pitches. Items are attacked one at a time in explicit improvement sessions, normally through the factory lifecycle.

Status meanings:

- `in-flight`: an approved pitch is currently in the factory lifecycle or ready to be submitted next.
- `shaped`: a pitch exists but has not entered the factory lifecycle.
- `registered`: evidence is captured, but no improvement session has started.
- `contained`: immediate operational noise is contained; root cause remains open.
- `done`: validated and no longer actionable.

## In-flight / shaped

| Priority | Item | Status | Evidence / pitch | Notes |
|---|---|---|---|---|
| 1 | Tactical Sudoku PWA cache/deploy repair | in-flight | `.factory/pitches/sudoku-pwa-cache-tactical-correction.pitch.md`; intake `13113ddf-abaf-43e8-88fd-a3c3850db461` | Original workflow-editing correction was impossible under deterministic workflow denylist; tactical pitch must repair production without workflow edits. |
| 2 | MP-29 merge-conflict correction loop | shaped, user-approved for submission after MP-28 | `.factory/pitches/mp29-merge-conflict-correction-loop.pitch.md` | Must let the factory correct stale/conflicted branches on the same branch instead of manual re-entry. |
| 3 | Sudoku modular architecture restructure | shaped, not submitted | `.factory/pitches/sudoku-modular-architecture-restructure.pitch.md` | Reduce routine product/validation merge conflicts through module boundaries and scalable validation. |

## Registered frictions and defects

| Item | Status | Evidence | Desired improvement session |
|---|---|---|---|
| Merger retries conflicted branches unchanged | registered, covered by MP-29 pitch | `.factory/journal/20261226-115955Z-evidence-merge-conflict-correction-emulation.md` | Implement MP-29. |
| Correction delivery diff base becomes stale after integrating newer main | registered, covered by MP-29 pitch | same journal entry and reverted diagnostic patch evidence | Implement MP-29; never operator-patch as final fix. |
| Parallel feature branches built from the same old main become serially stale | registered | stress-round journal and `.factory/journal/20261226-122229Z-decision-factory-native-conflict-remediation.md` | MP-28 dependency release plus MP-29 correction loop; then pace remaining Sudoku features causally. |
| Centralized Sudoku implementation/validation surfaces invite routine conflicts | registered | current `app.js`/`validate.sh`; `.factory/pitches/sudoku-modular-architecture-restructure.pitch.md` | Modular architecture pitch. |
| Service worker cache-first behavior can serve stale application code indefinitely | in-flight | `.factory/pitches/sudoku-pwa-update-deployment-correction.pitch.md` | PWA update correction. |
| Deployment artifact uses a manual copy list and omitted `generator.js` from production | in-flight | same pitch; live `/sudoku/generator.js` returned 404 before correction | PWA update correction with mechanical artifact validation. |
| LiteLLM free-tier rate limits create retry cascades and escalations | registered | multiple intervention requests around MP-28/Sudoku audits | Improvement session on controlled re-dispatch/pacing or provider capacity; do not fire multiple expensive chains at once. |
| Dispatcher process can die unnoticed; manual restart is required | registered | repeated operational restarts during this round | Improvement session for supervision/health alerting; no silent self-healing. |
| Stress pacer idle detection mistook a dead dispatcher for an idle factory and enqueued a batch | contained | `.factory/journal/20261226-081346Z-evidence-stress-abandon-redispatch-containment.md` | Replace operator pacer with MP-28 Reactor or fix pacing signals. |
| Local running machinery diverges from advancing remote main; fast-forward sync is impossible once local journal commits exist | registered | MP-19 sync model vs current `penguin` branch divergence | Improvement session for operator sync/deployment model; provisioner/control-plane vision may subsume it. |
| MP-28 builder had container/network friction reaching the real broker harness | registered | MP-28 build logs around `lenovo.local` / Tailscale resolution | Improvement session for harness networking or documented broker access seam. |
| Safe workflow-change capability for user-approved deployment corrections | registered | `.factory/journal/20261226-162832Z-evidence-mp28-merge-and-cache-policy-containment.md` | Shape MP/control-plane improvement after tactical production repair; requires explicit authorization model, not blanket denylist removal. |
| Policy violations report only a count, not the exact rule/path | registered | same journal entry; delivery error omitted the violating rule | Improvement session for machine-readable policy failure details in dispatcher/job evidence. |
| Operator journal heredoc once interpolated backticks and required a corrective commit | registered | commits `3208d40` and `2f3b422` | Operator discipline: quoted heredocs for journal entries. |
