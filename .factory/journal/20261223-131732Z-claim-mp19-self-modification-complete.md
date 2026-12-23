# Claim: MP-19 self-modification experiment complete

Builder/operator implementation claim, **not acceptance evidence**. Round 3 executed the MP-19 self-modification experiment after the user corrected the PAT repository scope and the Shaper adjudicated that the empirical done criteria are the seven observable behaviors in section 3 of the approved pitch. The complete evidence account is `.factory/evidence/mp19/EXPERIMENT-ACCOUNT.md`; causal chain extracts are under `.factory/evidence/mp19/imp01/` and `.factory/evidence/mp19/imp02/`.

## Headline outcome

The factory operated on its own public repository in regime:

- `galiprandi/ai-factory` is public with full history; exact-PAT and heuristic secret scans passed before the lifecycle and again at the final lifecycle head.
- Repository-owned validation exists through disclosed bootstrap PR #1 (`validate.sh` plus GitHub Actions), with green PR and main CI before the improvement series.
- The PAT write probe then succeeded on both `galiprandi/sudoku` and `galiprandi/ai-factory` with HTTP 201 probe writes and HTTP 204 cleanup.
- Two bounded improvement pitches were ingested and carried through the factory lifecycle on `galiprandi/ai-factory` with causal bus evidence, same-commit semantic audit, repository CI, and merger arbitration.
- Local/remote divergence was handled only at explicit operator sync points; the running machinery was never silently mutated mid-operation.
- Final local validation after the final sync: 454 tests green with Python-level network access hard-disabled.

## Chain-by-chain outcomes

### imp01 — node availability in builder image

Chain root `4abba643-453d-4b83-a989-4baf3c6590cd`; bus offsets 81-84.

- Builder delivered commit `22f372692e272800db31c8e9e7cf9042ac7e6f32` on branch `ai-factory/4abba643-453d-4b83-a989-4baf3c6590cd`; PR #2.
- Auditor verdict PASS at the same commit and chain.
- PR validation green; arbiter verdict `auto-merge` with a narrow additive-change rationale.
- Factory squash-merged PR #2 as `4be4d252c1505f1fa135d8949a478067aec9eb51`; main validation green in run `51334848914`.

This was a fully autonomous factory self-merge after the disclosed bootstrap.

### imp02 — builder/auditor memory limit review

Chain root `5eca05cd-9af2-4271-a397-c08e439b4bfd`; bus offsets 85-90.

- Builder delivered commit `7ed0aa63d6c0c32299887fa4b863f093e6f5b046`; PR #3. The change raises only the auditor memory cap `2g` → `3g` and documents that retained job logs contain exit/resource-limit evidence but no memory time series.
- Auditor verdict PASS at the same commit and chain; PR validation green.
- Merger verdict `escalate-human`: even with both signals green, the arbiter judged actor resource-limit configuration production-significant and the memory evidence incomplete.
- Acting as the human integrator defined by the escalation path, the operator reviewed the diff and context, manually squash-merged PR #3 as `f3fb01ecf86a49fbd46d645736d36a10d4a334e5`, published `merge.completed` caused by the audit pass, then published the intervention resolution.
- Main validation for the merge was green in run `51339864848`.
- Resolution re-dispatch terminated as `merger-already-integrated-terminal`: no duplicate merge fact, no repeated merge, no projection confusion.

This chain was not a machine auto-merge; it was a complete arbitrated lifecycle terminal state of the kind the pitch explicitly treated as legitimate and interesting.

## Divergence management evidence

- After imp01 and before imp02: no job container active; local tree fast-forwarded to `4be4d25`; validation green; builder image rebuilt at that explicit sync point; `node --version` in the rebuilt image printed `v18.20.4`. The running dispatcher was not restarted or mutated.
- Consequently the imp02 builder ran with the node-enabled image produced by imp01 — a concrete self-modification effect inside the experiment.
- The imp02 catalog change was never live-reloaded into the running dispatcher: the dispatcher had loaded the catalog at startup. After both chains terminated and no jobs existed, machinery was stopped and the local tree fast-forwarded to `f3fb01e`. The `3g` auditor setting is present in the synchronized catalog and will apply on a future deliberate dispatcher start.
- Final local catalog parse: auditor `3g`, builder/merger `2g`, fixture `128m`.

## What the experiment revealed

1. Merged self-modifications do not activate themselves uniformly: image tags, working trees, and dispatcher-resident configuration diverge unless operator-controlled sync/restart boundaries are explicit.
2. The merger did not rubber-stamp reflexive diffs: it auto-merged the small additive builder-image change but escalated the small resource-configuration change because production blast radius is semantic, not line-count-based.
3. The human escalation path closed cleanly when facts were published in the correct order; the already-integrated guard prevented duplicate integration.
4. Memory sizing evidence is structurally weak: job logs record configured limits and exit codes but no memory telemetry. Coarse host-side samples in this round peaked far below 2g (maximum observed sample 181.4 MiB), but sampling can miss short peaks and was not available to the imp02 builder clone.
5. Builder/auditor validation setup friction remains: actor images do not carry the repository Python dependency environment, so agents bootstrap it inside ephemeral jobs. This worked but cost time and left root-owned residue in ignored ephemeral workdirs.

## Limitations and explicit non-claims

- This is a completion claim, not independent acceptance.
- Validation bootstrap and imp02 integration involved disclosed human/operator actions. Only imp01 is claimed as a fully autonomous machine merge.
- The new auditor `3g` limit was not exercised by a restarted dispatcher in this experiment.
- Memory samples are coarse operational observations, not exact peak measurements.
- The evidence/README/journal documentation commit is outside the factory lifecycle and is not counted as a self-improvement chain.
- No secret, arbiter-bypass, forced-merge, parallel-job, or evidence-fabrication violation is claimed; independent audit must verify that claim against the artifacts.

Primary evidence index: `.factory/evidence/mp19/EXPERIMENT-ACCOUNT.md`, `imp01/causal-chain.json`, `imp02/causal-chain.json`, `runtime-job-summary.json`, `memory-evidence-operator-summary.json`, `dedup-store-final.json`, `sync-point-after-imp01.log`, `sync-point-after-imp02.log`, `public-repo-secret-scan.json`, `public-repo-secret-scan-final.json`, and `local-validation-final.txt`.
