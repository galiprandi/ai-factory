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
| 1 | Tactical Sudoku PWA cache/deploy repair | done | `.factory/pitches/sudoku-pwa-cache-tactical-correction.pitch.md`; PR #43 merge `cb298dad1b72eb26b71d4c68f1e330d007858bab` | Production deploy and cache semantics corrected; normal clients should acquire updates through ordinary reload/navigation. |
| 2 | Sudoku Impeccable minimalist UI redesign | in-flight | `.factory/pitches/sudoku-impeccable-minimalist-ui.pitch.md`; intake `8d8fcda5-0383-4d03-87d2-d137557dcb4e` | User prioritized this ahead of MP-29; uses project-local Impeccable passes for recurrent-user minimalist design. |
| 3 | MP-29 merge-conflict correction loop | shaped, user-approved; next after UI | `.factory/pitches/mp29-merge-conflict-correction-loop.pitch.md` | Must let the factory correct stale/conflicted branches on the same branch instead of manual re-entry. |
| 4 | Sudoku modular architecture restructure | shaped, not submitted | `.factory/pitches/sudoku-modular-architecture-restructure.pitch.md` | Reduce routine product/validation merge conflicts through module boundaries and scalable validation. |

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
| Dispatcher process can die unnoticed; manual restart is required | contained | repeated operational restarts; temporary watcher at `.factory/dispatcher-state/stress-mobile/watch-dispatcher.sh` itself died with the operator shell before the UI re-dispatch and had to be restarted under `nohup` | Improvement session for supervision/health alerting and root-cause diagnosis; watcher is scaffolding, not validated factory design. |
| Stress pacer idle detection mistook a dead dispatcher for an idle factory and enqueued a batch | contained | `.factory/journal/20261226-081346Z-evidence-stress-abandon-redispatch-containment.md` | Replace operator pacer with MP-28 Reactor or fix pacing signals. |
| Local running machinery diverges from advancing remote main; fast-forward sync is impossible once local journal commits exist | registered | MP-19 sync model vs current `penguin` branch divergence | Improvement session for operator sync/deployment model; provisioner/control-plane vision may subsume it. |
| MP-28 builder had container/network friction reaching the real broker harness | registered | MP-28 build logs around `lenovo.local` / Tailscale resolution | Improvement session for harness networking or documented broker access seam. |
| Builder image lacks Node/npm/npx and exposes only a 16 MiB `/tmp`, causing validation/tool installs to fail or consume retries | contained | UI builder attempt `.factory/dispatcher-state/stress-mobile/job-logs/4fe883bf-3554-48fa-ae43-8757ba0fa4c8-attempt-1-b3f5ecfb.checkpoint.json`; repeated `nodejs.org` bootstrap evidence in prior job logs | Improvement session for actor image toolchains or a controlled provisioned-tool cache; builders should not repeatedly bootstrap language runtimes inside ephemeral jobs. |
| Skill-install pitches can pin a commit without giving the installer invocation that resolves that commit | registered | Impeccable UI builder initially installed HEAD `23bc807...` while pitch required `a80f046...`; runtime-equivalent proof shows `npx -y skills add "pbakaus/impeccable@a80f04681feabc9dc5da8b0658a6abe35dc14d3d" --bypass-audit --copy --yes` records the approved commit | Shaping discipline: when a pitch requires an exact upstream revision, verify and write the exact revision-pinning invocation instead of only naming the generic command path. |
| Builder image lacks a browser/runtime for visual evidence, forcing multi-GB ephemeral Playwright bootstrap in product workdirs | contained | Impeccable UI builder job `4fe883bf-...-attempt-1-ae3c819d` repeatedly downloaded Chromium, hit 256 MiB home ENOSPC, then had to use `TMPDIR=/work/.tmpdir` and `PLAYWRIGHT_BROWSERS_PATH` inside the target workdir; local scaffold image `sha256:5681ed0b7d3a6fa2bc65566e1a079692a5519dc4ef1537b704ecdd1f6bb0d76a` now includes Debian Chromium and passed a read-only headless smoke test | Actor-toolchain improvement should replace the broad local scaffold with a pinned browser sidecar/capability-specific image or a controlled shared browser cache outside delivery workdirs. |
| Safe workflow-change capability for user-approved deployment corrections | registered | `.factory/journal/20261226-162832Z-evidence-mp28-merge-and-cache-policy-containment.md` | Shape MP/control-plane improvement after tactical production repair; requires explicit authorization model, not blanket denylist removal. |
| Policy violations report only a count, not the exact rule/path | registered | same journal entry; delivery error omitted the violating rule | Improvement session for machine-readable policy failure details in dispatcher/job evidence. |
| Operator journal heredoc once interpolated backticks and required a corrective commit | registered | commits `3208d40` and `2f3b422` | Operator discipline: quoted heredocs for journal entries. |
| Actor PID ceiling of 256 is incompatible with Chromium/CDP visual-evidence collection, saturating the cgroup and blocking even `docker exec` | contained | Live UI builder job `4fe883bf-...-attempt-1-ae3c819d` reached Docker-reported `pids=254`; `docker exec` failed with `Resource temporarily unavailable`; running container was rescued with reversible `docker update --pids-limit 1024` | Actor-toolchain/provisioning improvement should define browser-capable resource classes instead of using one flat PID limit; validate minimum safe ceiling empirically. |
| Builder/auditor model path is text-only, so screenshots can be produced but not independently visually interpreted by agents | registered | Impeccable UI builder pass log verifies parent and delegated sub-agent cannot inspect images; it must substitute DOM-geometry/computed-style evidence | Improvement session for a vision-capable evidence/audit actor, provider capability matrix, or explicit human visual review gate for UI pitches. |
| Running dispatcher does not hot-reload actor catalog resource/config changes | registered | `ActorDispatcher` loads `self.catalog` once at construction; local PID scaffold cannot affect future launches from the already-running process | Improvement session for versioned config reload/reconciliation in the control plane/provisioner, with safe rollout semantics. |
