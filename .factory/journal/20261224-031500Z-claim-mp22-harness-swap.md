# MP-22 harness swap — Builder implementation claim

**This is an implementation claim, not acceptance evidence. Independent audit is required.**

Approved scope: `.factory/pitches/mp22-harness-swap.pitch.md`. This claim reports what was implemented and measured; it does not certify acceptance. The exercise was validation, not migration: the devin operational catalog remains the default.

## 1. Implemented surface

### Generic runtime auth injection

The pre-MP-22 runtime hardcoded devin authentication mechanics for git-delivery jobs. That was an implementation deviation from the harness-agnostic design, even though the ACP transport itself was generic. MP-22 repaired it without harness-named runtime branches:

- `ai_factory_runtime/catalog.py` now validates generic runtime `environment` and `auth_mounts` fields. Catalog entries carry locations only, never credential values. Credential-shaped environment variable names are rejected.
- `ai_factory_runtime/runtime.py` bind-mounts catalog-declared host auth files/directories read-only, fails closed before launch if material is absent, runs job containers as the invoking host uid/gid, creates only the minimum ephemeral writable parent tmpfs directories required under the container home, and redacts injected credential-shaped material before checkpoints/job logs persist.
- `_home_scoped_auth_parent_dirs()` derives tmpfs parents purely from mount paths. There is no `if opencode/agy/pi/devin` branch in runtime core.
- `contracts/actors/actor-catalog.v1.json` now expresses devin's existing auth injection through the same generic mechanism. Devin model pinning and actor identity are unchanged.

### Harness images and deploy-time catalogs

Added:

- `actors/builder_opencode/` + `contracts/actors/actor-catalog.opencode.v1.json` — opencode v2.5.1, command `opencode acp`, image `ai-factory-builder-opencode:local` (`3b8e3da6fac4`).
- `actors/builder_agy/` + `contracts/actors/actor-catalog.agy.v1.json` — agy 1.6.3, command `agy acp --dangerously-skip-permissions`, image `ai-factory-builder-agy:local` (`fbde8729612f`).
- `actors/builder_pi_acp/` + `contracts/actors/actor-catalog.pi-acp.v1.json` — pi 1.6.1 behind pi-acp 0.0.36, command `pi-acp`, image `ai-factory-builder-pi-acp:local` (`7e96e4caa6ec`).

All three images follow the builder pattern: ACP stdio process, no auth baked into the image, git/tooling present, mediated dumb pipe available. opencode/agy copy host-installed binaries into a temporary build context; pi and pi-acp are pinned public npm packages installed in-image.

Separate catalogs are not a workaround added for this MP; they are a consequence of the pre-existing catalog invariant that exactly one actor may react to one event type. Harness selection is therefore a deploy-time catalog choice.

### agy host-auth adaptation seam

`scripts/actors/materialize_agy_auth.py` extracts agy's OAuth payload from the host Secret Service keyring and writes it as a transient mode-0600 file for the catalog-declared mount. The runtime deliberately does not learn about GNOME keyrings or agy token formats. The transient token file was removed after validation and is absent at claim time.

## 2. Validation chain evidence

Three real Sudoku increments were ingested and executed with only the builder role swapped. Auditor and merger remained devin. Primary machine evidence: `.factory/evidence/mp22/chain-artifacts/chain-summary.json`; bus window: `.factory/evidence/mp22/bus/bus-window.jsonl` (offsets 95–114, SHA-256 `47a3736dd7c8c1d145eea25004164eabcbaa1c0741e971dbb869c9392af731e5`).

| harness | pitch event | PR | validated commit | merge commit | audit | merger | pitch→merge |
|---|---:|---:|---|---|---|---|---:|
| agy | `daa62e07-7dbd-4905-b13f-54eef14c7b42` | galiprandi/sudoku#21 | `6bc96975e960cfa06a781d5951015c8df6cd9211` | `d164fad750002f96a727befaecc3b02e9c105864` | pass | auto-merge squash | 135.689 s |
| opencode | `b7c0aab5-da78-48c4-8224-a949b4a436fe` | galiprandi/sudoku#22 | `97e411c00962a76788d2737489788bf1af80b8e2` | `1629ba07b2fdd4ffd3b0fac5adcd81c59fccce9e` | pass | auto-merge squash | 220.379 s |
| pi-acp | `27870776-1c76-47ad-ad74-e998eeae6615` | galiprandi/sudoku#23 | `12ec270af7c7bcbf1ae1c2ebd6545bc0015de4fd` | `0472fdd249f733aaae6e4168f8bf3cece487a06f` | pass | auto-merge squash | 150.267 s |

The delivered work was small but real product-plus-validation work, not toy prompts:

- agy: added referrer-policy metadata to `index.html` and added 46 lines of validation coverage in `validate.sh` (2 commits, 47 additions total).
- opencode: added color-scheme metadata to `index.html` and validation coverage in `validate.sh` (2 commits, 43 additions total).
- pi-acp: added mobile-web-app capability metadata to `index.html` and validation coverage in `validate.sh` (1 commit, 41 additions total).

GitHub verification artifacts show all three PRs closed/merged and all exact-head validation workflow runs successful: `.factory/evidence/mp22/chain-artifacts/github-pr-verification.json` and `github-check-verification.json`. Final `main` content contains each of the three metadata tags exactly once: `final-main-metadata-inspection.json`.

## 3. Consumption and cost honesty

Usage extraction is committed under `.factory/evidence/mp22/usage/`: raw protocol usage facts in `acp-usage-raw.jsonl`, per-job summary in `acp-usage-job-summary.json`, extraction manifest in `acp-usage-extract-manifest.json`. The extraction copies usage/cost/linkage fields only and excludes prompts, reasoning, message text, tool content, and credentials.

| actor/job | total tokens | input | output | thought | cached read | measurement basis | native cost |
|---|---:|---:|---:|---:|---:|---|---|
| builder.agy | 140,928 | 31,748 | 4,059 | 2,316 | 105,121 | `prompt_response_usage` | absent |
| builder.opencode | 248,086 | 17,140 | 2,621 | 2,969 | 225,356 | `prompt_response_usage` | present: `0.0 USD` |
| builder.pi_acp | unavailable | unavailable | unavailable | unavailable | unavailable | `unavailable` | absent |
| devin auditor/merger jobs | 13,778–21,873 each | measured | measured | not populated | measured | `prompt_response_usage` | absent |

Harness-specific facts:

- **opencode** is the only harness that emitted a native cost report. The exact report was amount `0.0`, currency `USD`. This is a protocol-reported zero, not an independently reconciled provider invoice.
- **agy** emitted detailed token usage, including `_meta.antigravity.turnUsage`, but no cost field. Provider-side marginal cost is unavailable in protocol evidence.
- **pi-acp** did not populate `PromptResponse.usage` at all. It emitted 17 `usage_update` notifications containing only context occupancy (`used` up to 10,119 of `size` 1,048,576). The extraction honestly records `measurement_basis: unavailable`; no fallback estimate was invented. Cost is likewise unavailable.
- pi-acp model identity is not exposed in the ACP stream. The committed catalog mounts only pi's native `auth.json`; pi 1.6.1 default-resolution order plus the observed 1,048,576 context size strongly indicate the built-in nvidia default model, but that is inference, not protocol fact.

This is exactly the coverage variance the pitch asked to document: token accounting is correct where the harness reports it, explicitly absent where it does not, and no estimator was substituted.

## 4. The agnosticism account

### Evidence for the thesis

1. One generic ACP runtime drove three independent harness implementations through the complete factory lifecycle: ACP session, mediated-tool-capable container, credential-free git workdir, commit/diff policy enforcement, push/PR delivery, devin audit, check arbitration, and squash merge.
2. No runtime-core change was needed between harness chains. Swapping the builder meant starting the dispatcher with a different catalog file.
3. The git delivery wrapper did not care which harness wrote the commits. Diff inspection, policy evaluation, push, PR creation, audit causation, and merge arbitration all worked unchanged.
4. The same mediated MCP server configuration was accepted in all builder sessions. Because no builder needed human help, actual `request_human_help` invocation was not exercised; the claim is session/transport compatibility, not a proven help invocation.
5. pi-acp ultimately required no custom provider configuration in the committed catalog. Its validation chain ran after the temporary `models.json`/local-LiteLLM mounts had been reverted, using only the harness-native pi auth file.
6. Devin auditor and merger behavior remained operational inside all three chains: six devin jobs completed with measured usage, pass audits, and correct merge outcomes.

### Adaptations that were needed, and what they mean

1. **Pre-existing implementation dent repaired:** auth injection had been hardcoded around devin. This was not evidence that ACP cannot be harness-neutral; it was evidence that the factory implementation had not yet fully honored its own abstraction. MP-22 repaired it using generic catalog data.
2. **Generic container identity/home repair:** harnesses expect to write runtime state beside home-scoped auth files. The fix was generic host-uid execution plus path-derived tmpfs parents, not harness-specific logic.
3. **agy keyring adaptation:** agy stores OAuth material in Secret Service rather than a file. A host-side operator helper materializes a transient file. This is a real deployment adaptation and a thesis-relevant finding: ACP standardizes the agent protocol, not authentication storage.
4. **Image packaging differences:** opencode/agy binaries had to be copied from host installations; pi/pi-acp could be pinned from npm. This is packaging variance, not runtime machinery variance.
5. **Catalog uniqueness:** alternative builders cannot coexist in one catalog because the factory intentionally fails closed on ambiguous actor selection. Separate deploy-time catalogs are the supported mechanism.

### Harness-specific runtime-core hacks

Zero. I found no harness-named conditional in runtime core after the repair. The generic mechanism carries the variance.

### Failure or coverage limitations

1. pi-acp does not provide final token usage through `PromptResponse.usage`; consumption coverage is therefore partial for that harness.
2. opencode's native cost exists but reported zero, so a nonzero real-invoice cost path remains unmeasured.
3. The mediated help tool was not invoked by any chain; full semantic mediation behavior under alternative harnesses remains untested even though session setup succeeded.
4. No full post-MP-22 devin-builder chain was run. Devin regression evidence is strong but exact-combination coverage is incomplete: a devin builder container probe completed with usage, six devin auditor/merger jobs ran in the real chains, and all regression suites passed. This limitation is stated rather than hidden.

## 5. Operational correction discovered during evidence review

Commit `a5645d0` temporarily added pi `models.json` and the deprecated local LiteLLM key file as auth mounts. Commit `ea94a64` reverted that addition before the pi-acp dispatcher started: the revert timestamp was 02:55:15Z and the first pi-acp dispatcher startup log was 02:55:53Z. Therefore the actual pi-acp validation chain used the committed auth-only catalog, not the temporary Lenovo/LiteLLM provider configuration. Any earlier operator-note implication that the merged pi chain used the Lenovo provider is incorrect. A post-chain probe against the current committed catalog also completed `end_turn` with the same pi-acp usage dialect: `.factory/evidence/mp22/probes/pi-acp-current-catalog-probe.json`.

This correction is important in both directions: it removes a secrets-management concern from the final catalog and strengthens the agnosticism result, because pi-acp worked with only its native auth file.

## 6. Regression evidence

All final local regression artifacts are under `.factory/evidence/mp22/regression/`:

- `python -m unittest`: **474 tests OK** (`unittest.exitcode=0`).
- `./validate.sh`: **PASS**, including offline/no-network evidence (`validate.exitcode=0`).
- no-network suite: **PASS** (`no-network.exitcode=0`).
- MP-20 economics reproducibility: usage raw/summary byte-identical, economics derived tables byte-identical, analysis identical except `generated_at` (`mp20-economics-reproducibility.json`).
- devin container regression probe: `end_turn`, populated `PromptResponse.usage`, context size 262144 (`.factory/evidence/mp22/probes/devin-container-regression-probe.json`).

## 7. Credential boundary and evidence custody

- No credential values are present in catalogs, Dockerfiles, images by construction, journal, or committed evidence.
- Auth material enters containers only as catalog-declared read-only runtime mounts.
- Runtime redaction is generic over injected auth material.
- The transient agy token file was deleted after the agy validation chain.
- Credential scan over the completed `.factory/evidence/mp22/` evidence set before commit: zero hits (`.factory/evidence/mp22/evidence-credential-scan.json`).
- Full dispatcher job logs remain operator-local under `.factory/dispatcher-state/mp22/`, consistent with prior MPs; committed usage evidence carries source SHA-256 linkage and excludes behavioral content.

## 8. Commits and remaining judgment

Implementation commits through this claim:

- `31e8cc2` — generalized runtime auth injection across harnesses
- `5edd64a` — alternative ACP builder harness packaging
- `9af295d` — completed runtime injection, validation inputs, agy materialization helper
- `a5645d0` — temporary pi provider mounts
- `ea94a64` — revert of those temporary mounts before the pi-acp chain

The evidence set, README documentation, machine-readable agnosticism account, and this claim are the final MP-22 builder artifacts for audit. Independent audit must decide whether the evidence satisfies the approved pitch, especially the stated pi-acp measurement limitation and the absence of a full post-change devin-builder regression chain.
