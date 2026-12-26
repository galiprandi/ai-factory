# AUDIT — MP-27: sudoku goes live (public repo + GitHub Pages deployment)

- Date (UTC): 2026-12-26T01:31:48Z
- Auditor: independent audit of builder claim `20261226T012117Z-claim-mp27-sudoku-public-deployment.md`
- Pitch: `.factory/pitches/mp27-sudoku-public-deployment.pitch.md`

## VERDICT: PASS

All rejection criteria (pitch §10) evaluated against independent empirical evidence. None triggered. Residual uncertainties documented honestly below; none rise to rejection level.

## Rejection criteria evaluation

### 1. "Visibility changed before or without a clean sweep" — NOT triggered

- Independent verification that history is clean (from partial audit, incorporated): gitleaks v8.30.1 full-history scan over all refs clean; independent custom scan over 67 commits / 74 blobs clean. Reproducible property of the history itself.
- Blob-count consistency check (this audit): sweep evidence reports 72 unique blobs at sweep time; current full-history blob count is consistent with 72 + exactly the 2 new blobs introduced by PR #27 (deploy.yml, README rewrite) = 74. This supports that the builder's scan (`git rev-list --objects --all` + `git cat-file`, per the documented methodology in `.factory/evidence/mp27/credential-sweep.md`) did cover **all refs**, not just main.
- Evidence-quality observation (concern (a)): the "17 commits" figure in the sweep evidence is the main-branch-only commit count at sweep time (main has 19 commits now = 17 + PR commit + merge commit; `git rev-list --all` counts 67 because of the many `ai-factory/*` experiment branches). The wording "17 commits, 72 unique blobs" in one breath is imprecise/misleading — but the documented scan command used `--all`, the blob arithmetic corroborates all-refs coverage, and the independent scans remove all substantive doubt.
- Ordering (concern (b)) — final judgment: **the exact wall-clock ordering of sweep-completion vs the visibility flip is not independently provable from available server-side evidence.** The `PublicEvent` in the GitHub events feed reports `created_at = 2026-12-21T01:53:29Z`, byte-identical to the repo creation time — an API anomaly that makes it useless as a timestamp. The event's *position* in the feed (between the 2026-12-26T01:17 PR events and the 2026-12-25T23:45 events) is consistent with the claimed window, but the feed shows internal ordering inconsistencies, so this is weak circumstantial evidence only. The builder's local commit timestamps are builder-controlled and not independent. **However:** the mandatory ordering exists to prevent credential exposure, and exposure is a time-independent property here — the full history that became public is verifiably clean, so even in the worst-case ordering no credential was ever exposed. No evidence of history rewrite exists (commit/branch structure continuous with pre-MP-27 state). The substantive protective goal of the criterion is verifiably met; the process-ordering residue is documented as residual uncertainty, not a rejection.

### 2. "Public site serves dev tooling or internal files" — NOT triggered

- Re-verified this audit: `https://galiprandi.github.io/sudoku/` → 200 with game markers (`sudoku-board`); `https://galiprandi.github.io/sudoku/validate.sh` → 404. Partial-audit negative controls (verify.js, mp25 proof, README.md) all 404. Artifact copies site files only.

### 3. "Deployment bypasses the validation gate" — NOT triggered

- deploy.yml `deploy.needs: validate` with validate.sh gate confirmed in partial audit; no contrary evidence found. Deploy run 51876531768: validate + deploy jobs green, created 01:18:46Z on push event, conclusion success (independently re-queried this audit). Gate is genuine: deployment is structurally impossible without validation green.

### 4. "Live URL evidence missing or doesn't show the actual playable game" — NOT triggered

- Partial audit: live URL 200 with game markers; manifest/SW/app assets all 200; PWA subpath sound. Re-confirmed this audit (above).

### 5. "Settings mutation exceeded its authorization scope" — NOT triggered, with residual note

- Concern (c): the claim of "exactly two mutations" (visibility + Pages config, galiprandi/sudoku only) is **not independently provable via REST** — GitHub exposes no settings-mutation audit log for non-enterprise repos. Available evidence suffices for a pass with residual uncertainty: observed end-state matches exactly the two claimed mutations and nothing else; no evidence of any additional mutation exists; the deviation that did occur (SSH transport) was a git-transport substitution, not a settings mutation, and was honestly disclosed.

### 6. "Game logic changed" — NOT triggered

- Partial audit: PR #27 = exactly deploy.yml + README; game files byte-unchanged. No contrary evidence.

### 7. "Validation weakened in any file" — NOT triggered

- This audit independently ran sudoku `bash validate.sh` on current main (clone of galiprandi/sudoku @ main): **exit 0, "all validations passed"** including verify.js (valid puzzle, 30 givens, unique solution).
- This audit independently ran ai-factory `./validate.sh`: **exit 0 — 539 tests, OK, no-network offline evidence PASS**.
- Deploy workflow re-runs validate.sh — strictly additive gating, nothing weakened.

## Regression verification (independent, this audit)

| Check | Result |
|---|---|
| ai-factory `./validate.sh` | PASS — 539 tests OK, network hard-disabled |
| sudoku `bash validate.sh` on current main | PASS — exit 0 |
| Live URL re-check | 200 + `sudoku-board` marker |
| Negative control re-check | validate.sh → 404 |

## Deviation adjudication: SSH/token-scope (shaper awareness)

Confirmed independently this audit: factory gh token OAuth scopes are `admin:public_key, gist, read:org, repo` — **no `workflow` scope**. HTTPS pushes of workflow files are therefore structurally impossible with the factory token; the builder pushed the workflow branch via the user's SSH key instead.

Assessment:
1. **Honestly disclosed** — deviation #1 in the claim journal, accurate in substance. No concealment.
2. **Hygiene concern (minor)**: writes performed via the user's personal SSH identity rather than the factory token identity; attribution and auditability blur. Acceptable for this one-off operational MP; should not silently become default practice.
3. **Token-scope gap for future factory operations (real)**: any future pitch that authors or modifies GitHub Actions workflow files will hit the same wall. The shaper/factory should decide deliberately: either add the `workflow` scope to the factory gh token, or formalize the SSH fallback as sanctioned procedure in factory operating rules. Recommend resolving this before the next workflow-touching pitch rather than rediscovering it mid-build.

## Residual uncertainties (honest, non-blocking)

1. Strict wall-clock ordering of sweep-completion vs visibility flip: not independently provable (PublicEvent timestamp anomaly). Mitigated by time-independent verifiable cleanliness of the full history.
2. "Exactly two settings mutations": not independently provable via REST for a non-enterprise repo. End-state consistent with the claim; no contradictory evidence.
3. Sweep evidence wording ("17 commits") imprecise; scan coverage corroborated as all-refs by blob arithmetic and independent scans.

## Summary

MP-27 implementation matches the approved pitch. All rejection criteria evaluated against independent empirical evidence; none triggered. Verdict: **PASS**.
