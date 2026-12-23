# MP-19 experiment account — self-modification in regime

Status: **completed experimental operation; implementation claim, not independent acceptance**. This account supersedes the earlier incomplete round-1/round-2 account. Those stopped rounds remain relevant custody evidence: round 1 stopped at the real PAT write-scope boundary, and round 2 stopped because the delegation prompt wrongly referenced a nonexistent done-criteria section. The Shaper adjudication in `.factory/journal/20261223-122355Z-adjudication-mp19-done-criteria.md` established that the done criteria are the seven observable behaviors in section 3 of `.factory/pitches/mp19-self-modification.pitch.md`, with sections 7 and 10 binding as negative constraints.

## 1. Bootstrap and credential boundary

### Public repository bootstrap

The factory repository was pushed public as `galiprandi/ai-factory` with the full **sanitized canonical** history (103 commits at bootstrap) and default branch `main`. Qualification: "full history" means every commit of the sanitized canonical lineage. Before publication, the original MP-11-era history — which accidentally contained `.browser-profile/` browser state — was rewritten with explicit user authorization, so original pre-rewrite SHAs (e.g. `fac2617`) do not exist on GitHub. The rewrite and its authorization are disclosed in `.factory/journal/20261223-141932Z-disclosure-mp11-history-rewrite-authorization.md`. This was explicitly authorized experiment setup, not a factory lifecycle merge. Evidence: `.factory/journal/20261223-113113Z-mp19-bootstrap.md` and `bootstrap-receipt.json`.

The repository hygiene scan before operation found:

- zero exact provisioned-PAT hits;
- zero non-fixture heuristic secret findings;
- `lenovo.local` only in explicit local-development broker configuration documentation or test/evidence material already assessed benign.

Evidence: `public-repo-secret-scan.json`. A final scan at lifecycle head `f3fb01ecf86a49fbd46d645736d36a10d4a334e5` scanned 1,381 reachable git objects / 9,520,087 bytes and again found zero exact provisioned-PAT or basic-auth hits and zero heuristic secret-shape findings in the added self-modification lines. Evidence: `public-repo-secret-scan-final.json`.

### PAT defect and correction

The initial task input overstated the PAT scope. The round-1 probe proved write success on `galiprandi/sudoku` but HTTP 403 on `galiprandi/ai-factory` (`pat-write-probe.json`). After the user rescoped the fine-grained PAT, the round-3 write probe succeeded with HTTP 201 probe writes and HTTP 204 cleanup on both repositories at 2026-12-23T12:26:45Z (`pat-write-probe-round3.json`). No plaintext PAT was written to evidence.

### Dogfooded validation bootstrap

The validation bootstrap was disclosed one-time setup because factory-delivered PRs cannot consume a repository workflow before that workflow exists on main:

- PR #1: https://github.com/galiprandi/ai-factory/pull/1
- squash merge: `662874846c8c1a16e38313d5925295caa7e0cae7`
- PR-head CI run `51322918449`: success, head `f8bd96bd04e877834d80a97c3bd4f114922d2c68`
- main push CI run `51323055586`: success, head `662874846c8c1a16e38313d5925295caa7e0cae7`
- local offline validation after bootstrap sync: 454 tests green (`local-validation-after-bootstrap.txt`)

Because the PAT initially could not write ai-factory, both setup commits were pushed through operator SSH and PR creation/merge used operator `gh`. This broader operator setup is disclosed in `bootstrap-receipt.json`; it is not evidence of factory lifecycle writes and emitted no `merge.completed` fact. The later improvement chains used the factory adapter PAT for their normal branch/PR/CI/merge operations.

## 2. Machinery starting posture

At 2026-12-23T12:30:40Z the operator started:

- ingestion API on `127.0.0.1:18080`, pid 836155;
- actor dispatcher, pid 836211, consumer group `ai-factory-actor-dispatcher-mp19`;
- dispatcher state root `.factory/dispatcher-state/mp19/`;
- dispatcher start offset 81 on `ai-factory.events.v1`;
- a coarse `docker stats` memory sampler at approximately 30-second intervals.

Evidence: `runtime/machinery-start-time.txt`, `runtime/ingestion-api.log`, `runtime/dispatcher.log`, `runtime/bus-tail-before-start.jsonl`, and `runtime/container-memory-samples.txt`.

All three actor images were built before ingestion. Pre-imp01 probes showed `node` absent from the builder image and present in auditor/merger images (`runtime/pre-imp01-image-node-probes.txt`). The dispatcher loaded the actor catalog once at process start. This fact matters for divergence management below.

## 3. imp01 — node availability in builder image

Chain root: `4abba643-453d-4b83-a989-4baf3c6590cd`
Complete causal evidence: `imp01/causal-chain.json`

| stage | bus offset / id | result |
|---|---:|---|
| pitch approved | 81 / `4abba643-453d-4b83-a989-4baf3c6590cd` | ingested 12:30:51Z (`imp01/ingest-receipt.json`) |
| implementation | 82 / `a8419867-78e8-498b-a0e2-e992a2292375` | commit `22f372692e272800db31c8e9e7cf9042ac7e6f32`, branch `ai-factory/4abba643-453d-4b83-a989-4baf3c6590cd`, PR #2 |
| semantic audit | 83 / `49f1b6e8-c665-475d-b2be-5e81a7fed50d` | PASS at same commit/chain |
| merger arbitration | 84 / `8a58738c-1f5d-4230-8f8d-7bb591a0babe` | verdict `auto-merge`; squash merge `4be4d252c1505f1fa135d8949a478067aec9eb51` at 12:41:51Z |

Machine receipts: `imp01/delivery-receipt.json`, `imp01/audit-receipt.json`, `imp01/merger-verdict.json`.

The delivered diff was limited to `actors/builder_devin/Dockerfile` and README documentation. The auditor ran the 454-test offline suite in its container and passed the diff. PR CI was green before merge (`imp01/github-pr2-during-audit.json`); main CI after the squash merge was green in run `51334848914` (`imp01/main-merge-check-state.json`). Final PR state: `imp01/github-pr2-final.json`.

The merger rationale treated this as a small additive image-package change with narrow blast radius. No human escalation occurred. This was therefore a fully autonomous factory self-merge after the disclosed bootstrap.

## 4. Explicit sync point after imp01

After imp01 merged and before imp02 was ingested, the operator verified that no job container existed, then:

1. pulled local `penguin` fast-forward from `24c0a04` to `4be4d25` (`sync-point-after-imp01.log`);
2. ran local offline validation: 454 tests green (`local-validation-after-imp01-sync.txt`);
3. rebuilt only the builder image at the explicit sync point;
4. verified `node --version` inside the rebuilt builder image: `v18.20.4`;
5. recorded the rebuilt image size as 818 MB.

Evidence: `runtime/post-imp01-builder-image-rebuild.log`.

The ingestion API and dispatcher processes were left running unchanged. This was deliberate divergence management, not silent mutation: the dispatcher code/catalog already loaded in memory stayed fixed, while new container launches resolved the updated local image tag. Consequently the imp02 builder job ran with the node-enabled builder image produced by imp01. This is the clearest in-regime self-modification effect observed.

## 5. imp02 — builder/auditor memory limit review

Chain root: `5eca05cd-9af2-4271-a397-c08e439b4bfd`
Complete causal evidence: `imp02/causal-chain.json`

| stage | bus offset / id | result |
|---|---:|---|
| pitch approved | 85 / `5eca05cd-9af2-4271-a397-c08e439b4bfd` | ingested 12:42:53Z (`imp02/ingest-receipt.json`) |
| implementation | 86 / `27aa6fb1-6a45-46d2-943c-ef867f88f1e3` | commit `7ed0aa63d6c0c32299887fa4b863f093e6f5b046`, branch `ai-factory/5eca05cd-9af2-4271-a397-c08e439b4bfd`, PR #3 |
| semantic audit | 87 / `da621f0f-390b-4c01-a859-ed43c41aed8c` | PASS at same commit/chain |
| merger arbitration | 88 / `15f7154c-64a4-46cb-aedd-5b367cb050b6` | verdict `escalate-human` |
| human integration fact | 89 / `a9fc90f8-741f-4337-9875-96621eba02f9` | manual squash merge `f3fb01ecf86a49fbd46d645736d36a10d4a334e5` recorded as `merge.completed` |
| intervention resolution | 90 / `3785719f-9e94-456b-a955-4b3004681fad` | resolution recorded, caused by the merger escalation |

Machine receipts: `imp02/delivery-receipt.json`, `imp02/audit-receipt.json`, `imp02/merger-verdict.json`.

### Builder outcome

The builder changed only:

- `contracts/actors/actor-catalog.v1.json`: auditor `memory_limit` `2g` → `3g`;
- README/catalog documentation explaining the evidence and limitation.

It deliberately left builder memory at `2g`. The builder commit states the central evidence limitation: retained job logs record configured resource limits and exit codes but no peak-memory measurement. The usable evidence was one MP-15 audit-trial exit -9 under `2g`, plus MP-18 first-attempt auditor/builder successes under `2g`. It did not fabricate measurements. Validation in the builder container: 454 tests green, 11 skipped. PR CI was green (`imp02/github-pr3-during-audit.json`).

### Audit outcome

The auditor passed the change. Its findings explicitly accepted the evidence review as honest: the diff did not invent unavailable memory measurements, documented the MP-15/MP-18 evidence basis, documented why the builder stayed at `2g`, changed no runtime machinery, and left other resource dimensions unchanged. Full findings are in offset 87 of `imp02/causal-chain.json`.

### Merger escalation and human resolution

The merger did **not** rubber-stamp the reflexive infrastructure diff. Even with audit PASS and green CI, it escalated because the diff modified production actor infrastructure configuration, and because the memory evidence was incomplete. Exact rationale: `imp02/merger-verdict.json`.

The operator then performed the human role defined by the escalation path:

1. reviewed the exact diff, audit pass, CI success, host memory posture, one-job-at-a-time dispatcher concurrency, and the fact that a cgroup memory limit is a cap rather than an allocation;
2. manually squash-merged PR #3 at 13:07:52Z as merge commit `f3fb01ecf86a49fbd46d645736d36a10d4a334e5` (`imp02/human-manual-merge-console.log`, `imp02/github-pr3-final.json`);
3. published `merge.completed` caused by the audit pass at offset 89 (`imp02/manual-merge-completed-payload.json`, `imp02/manual-merge-completed-publish.json`);
4. published `human_intervention.resolved` caused by the escalation at offset 90 (`imp02/intervention-resolution-payload.json`, `imp02/intervention-resolution-publish.json`).

Main CI for the squash merge was green in run `51339864848` (`imp02/main-merge-check-state.json`).

The resolution path then exercised the already-integrated guard: the dispatcher applied the resolution at 13:09:01Z, scheduled the retained merger trigger, detected the bus-visible manual merge and remote integration, and terminated as `merger-already-integrated-terminal` without emitting a duplicate merge fact or starting a real containerized merger job. Evidence: `runtime/dispatcher.log`, the `merger-preconditions` entry in `runtime-job-summary.json`, and `dedup-store-final.json` (all six MP-19 trigger records terminal `succeeded`; the merger trigger has `redispatch_count` 1 and completion event `a9fc90f8-741f-4337-9875-96621eba02f9`).

This chain is therefore not a machine auto-merge, but it is a complete arbitrated lifecycle terminal state explicitly allowed by the pitch: the arbiter escalated, the human integrated, and the bus causally accounts for every step.

## 6. Final divergence reconciliation

After the resolution and already-integrated terminal check, with no job containers running, the operator stopped the dispatcher, ingestion API, and memory sampler (`runtime/machinery-stop.log`). The operator then pulled local `penguin` fast-forward from `4be4d25` to `f3fb01e` (`sync-point-after-imp02.log`).

Final local validation after that sync: 454 tests green offline (`local-validation-final.txt`). The final local catalog parses with auditor memory `3g`, builder/merger `2g` (`final-catalog-memory-limits.json`).

Important activation boundary: the stopped dispatcher never live-reloaded the imp02 catalog change. It continued using the catalog loaded at startup while it ran. The `3g` auditor limit is now present in the synchronized working tree and will be loaded by a future dispatcher start; this experiment did not restart the machinery merely to activate it. Likewise, imp01 did not mutate already-built images retroactively; the builder image was rebuilt only at the explicit sync point. No silent mid-operation mutation occurred.

## 7. Runtime duration and memory observations

Machine-extracted summary: `runtime-job-summary.json` and `memory-evidence-operator-summary.json`.

| job | role | duration | coarse sampled peak memory | configured cap during run |
|---|---|---:|---:|---:|
| imp01 builder `4abba643...` | builder | 326.9 s | 181.40 MiB | 2g |
| imp01 auditor `a8419867...` | auditor | 246.8 s | 98.21 MiB | 2g |
| imp01 merger `49f1b6e8...` | merger | 69.1 s | 67.28 MiB | 2g |
| imp02 builder `5eca05cd...` | builder | 1187.9 s | 152.00 MiB | 2g |
| imp02 auditor `27aa6fb1...` | auditor | 184.4 s | 131.20 MiB | 2g |
| imp02 merger `da621f0f...` | merger | 25.7 s | 71.83 MiB | 2g |

The post-resolution merger-preconditions record was not a containerized agent job and has no memory sample.

These measurements are operational observations, not proof of true peak usage: sampling was approximately every 30 seconds, short-lived peaks can be missed, and there is no per-process breakdown. They were also host-side observations unavailable inside the imp02 builder clone. They do not invalidate imp02's honest statement that the job-log schema lacks memory telemetry; rather, they confirm that telemetry remains a factory instrumentation gap.

The imp02 builder's much longer duration is also factual evidence: the evidence review and documentation deliberation took about 20 minutes, versus about 5.5 minutes for imp01's straightforward image-line change. No timeout or resource failure occurred.

## 8. What self-modification revealed that external operation did not

1. **Activation divergence is real even when a merge is correct.** A merged Dockerfile change does not mutate an existing local image; a merged catalog change does not mutate a dispatcher process that loaded the catalog at startup. Explicit sync/restart boundaries are necessary and were documented.
2. **Self-modification can affect later jobs in the same experiment.** imp02's builder ran in the node-enabled builder image produced by imp01 because the operator rebuilt that image at a controlled sync point. This is genuine in-regime self-modification.
3. **The arbiter distinguished change kind, not merely diff size.** imp01 auto-merged; imp02 escalated despite being only two files and eight insertions/two deletions because actor resource configuration has production blast radius. This is evidence against a simple rubber-stamp interpretation.
4. **The escalation path closed without silent state confusion.** Human merge fact ordering mattered: `merge.completed` was published before the resolution. The resolution re-dispatch then terminated as already-integrated with no duplicate fact, no repeated merge, and no projection inconsistency.
5. **Resource telemetry is insufficient for the exact question imp02 asked.** The historical job logs contain resource configuration and exit codes, not memory time series. The exit -9 evidence is real but not a memory-usage measurement. Future instrumentation should capture container memory peaks/time series if memory sizing is to be evidence-driven rather than judgment-bounded.
6. **Agent environment setup friction is visible.** Builder/auditor images do not carry the repository Python dependency environment; agents bootstrap or install it inside ephemeral jobs to run validation. This worked, but contributed to setup time and left root-owned `.venv` residue in ignored local ephemeral workdirs because cleanup is best-effort. This is operational friction, not a chain failure.
7. **Reflexive operation did not expose secrets.** Every lifecycle receipt's credential scan/rescan reported zero token occurrences, and the independent final object scan passed.

## 9. Section-3 observable behavior account

1. **Repository bootstrap** — satisfied as disclosed setup: public repo created/pushed; PAT rescoped and write-proven on both repositories; secret scans passed.
2. **Dogfooded validation** — satisfied as disclosed bootstrap: `validate.sh` plus GitHub Actions workflow exist on main and were green before the improvement series.
3. **Self-improvement series** — satisfied: imp01 and imp02 both flowed pitch → builder → PR → audit → CI → merger arbitration → visible main integration. imp01 auto-merged; imp02 escalated and was human-merged through the designed resolution path.
4. **Divergence management** — satisfied: explicit sync points, no silent in-place mutation, controlled image rebuild, catalog activation boundary documented, final stop/pull/validation recorded.
5. **In-regime evidence** — satisfied: complete causal chains and arbiter verdicts are captured for both improvements.
6. **Experiment account** — satisfied by this document.
7. **README updated** — satisfied in the operator documentation commit accompanying this account: public status, self-modification operation, and divergence management are documented.

## 10. Limitations and non-claims

- This is not independent acceptance of MP-19; it is the operator/builder evidence account required by the pitch.
- The validation bootstrap and the imp02 integration were human/operator actions by design or necessity. Only imp01 was a fully autonomous machine merge. The experiment does not claim otherwise.
- The `3g` auditor limit was not exercised by a restarted dispatcher during this experiment. Its presence in the synchronized catalog is verified; runtime activation is deferred to the next deliberate machinery start.
- Memory samples are coarse operational evidence, not exact peak measurements.
- The final operator documentation/evidence commit is outside the factory lifecycle and is disclosed as such. It does not count as a self-improvement chain.
- The projection is a disposable cache; Kafka offsets 81-90 are the causal evidence source. `projection-final.txt` shows both MP-19 roots in merged state with zero malformed messages in the projection run, but it is corroborating evidence rather than truth independent of the bus.
