# Full pitch: MP-11 — Minimal GitHub adapter

## 1. Validated final objective

Provide the factory's credentialed deterministic git component: a library plus CLI that clones repositories into credential-free ephemeral workdirs, inspects diffs against a deterministic policy, pushes branches, and opens pull requests — so that future agent actors never see credentials and delivery is mechanically verified, proven against the real experiment repository `galiprandi/sudoku`.

## 2. Problem and evidence

The trust-boundary architecture (`.factory/journal/20261220-113000Z-decision-git-trust-boundary-architecture.md`) establishes: credentials never enter agent containers; the factory clones, the agent commits locally, the factory inspects and delivers. MP-11 is the credentialed component itself — deliberately shaped small and deterministic before MP-14 consumes it. Experiment target and product goal journalized (`20261221-020000Z`): `galiprandi/sudoku`, private, empty. PAT provisioning is a user manual step stored encrypted per the secrets-management skill. Round decisions: full flow (clone + diff-policy + push + PR, no merge), library + CLI form.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. `prepare_workdir`: clones a repository into a fresh ephemeral workdir using the factory credential on the host. The resulting workdir is **credential-free**: no token in `.git/config`, remotes, credential helpers, or files — verifiable by scanning. Actor git identity (name/email parameters) is preconfigured locally in the workdir.
2. `inspect_diff`: given a workdir and base ref, produces a machine-readable report of the diff — commits, files changed, per-file stats — and evaluates the deterministic policy: (a) denylist paths never touchable (`.github/workflows/` minimum, configurable); (b) secret-pattern scan of added content; (c) commit authorship must exactly match the expected actor identity; (d) empty diff detection. Violations are machine-readable, never silent.
3. `push_branch`: refuses unless policy passes; pushes the branch to the remote with the factory credential from the host; returns pushed ref metadata. Never force-pushes.
4. `open_pr`: opens a pull request via the GitHub API with title/body, returns PR number and URL. Existing-PR-for-branch is detected and reported, not duplicated.
5. CLI front exposes every operation for manual operation with clear non-zero exits and stderr diagnostics.
6. Secret handling: the PAT is decrypted from `~/secrets/ai-factory-github-pat` (sops) into memory at runtime — never written plaintext anywhere, never copied into workdirs, redacted from all output/errors. Missing/undecryptable secret fails closed.
7. Evidence against real `galiprandi/sudoku`: full cycle — prepare, simulated-actor commits, inspect pass, push, PR opened — plus negative evidence: policy-violating diff (touching `.github/workflows/`) never reaches the remote; authorship-mismatched commit blocks push; secret-pattern content flagged.
8. The adapter has no bus coupling: it is a passive deterministic tool. Emission of facts is the caller's concern (future MPs).
9. No new runtime dependencies beyond stdlib + existing pins (git CLI + HTTPS API via urllib; if a pinned addition is genuinely needed, justified explicitly).
10. README documents operations, credential model, policy rules, CLI usage, evidence reproduction.

## 4. High-level conceptual solution

A thin deterministic Python module using the git CLI and GitHub REST API over stdlib urllib, with a CLI front — the only component in the factory that ever touches the PAT, intentionally small and auditable.

## 5. Included scope

- Adapter library module and CLI.
- Deterministic diff policy with the four rule classes.
- Encrypted-secret runtime handling.
- Real evidence against galiprandi/sudoku (requires user-provisioned PAT).
- README documentation.

## 6. No-gos

- No merge operations — that is the Merger (MP-17).
- No force-push, no branch deletion, no history mutation, no repo administration.
- No bus facts, no event types, no dispatcher integration — MP-14 territory.
- No agent container integration — MP-14 territory.
- No broadened credential use: the host's gh OAuth token is never used by the adapter.
- No plaintext secret persistence, no secrets in logs/output.
- No mutation of MP-01–07/12-13 audited implementation.

## 7. Critical constraints

- The credential-free workdir guarantee is the core security invariant — evidence must scan and prove it.
- Token redaction must hold even across error paths (network failures, API error bodies).
- The adapter is single-credential scoped: configured for the sudoku repo; other repos are out of scope for evidence.
- All real GitHub side effects stay within the toy repository.

## 8. Builder freedoms

- Module layout, CLI command naming, report schemas.
- Policy implementation techniques and denylist configuration format.
- Workdir lifecycle mechanics (location, cleanup discipline).
- Exact secret-pattern ruleset (documented).

## 9. Rabbit holes and risks

### Rabbit holes

- Multi-repo/multi-org credential management, GitHub App migration machinery.
- Rich PR automation (reviewers, labels, templates).
- Signed commits, cryptographic provenance.
- Rate-limit engineering.

### Residual risks

- PAT lives encrypted at rest but plaintext in memory during operations — standard posture, documented.
- Secret-pattern scanning is heuristic — false positives/negatives possible; defense-in-depth not a guarantee.
- The toy repo accumulates experiment history — by design.
- Token scope mistakes at provisioning time are outside factory control.

## 10. Empirical done and acceptable evidence

1. Credential-free proof: after prepare, recursive scan of workdir (including `.git/`) finds zero occurrences of the token or credential material.
2. Real happy path on sudoku: branch with simulated actor commits pushed, PR opened — visible in GitHub, PR metadata returned correctly.
3. Policy negatives: workflow-path touch, authorship mismatch, secret-pattern content — each blocks push, remote unchanged (verified by API), machine-readable violation report.
4. Empty diff reported correctly; existing-PR branch detected without duplication.
5. Secret hygiene: no plaintext PAT in any file/output/log produced during evidence; missing-secret failure closed.
6. Offline unit tests green (mocked git/API seams); no-network evidence passes.
7. Idempotent-ish behavior documented: re-running push/PR operations does not corrupt or duplicate.
8. README reproduction.

## 11. Rejection criteria

- Token present in workdir, logs, or output in any form.
- Policy violation reaches the remote.
- Force-push or history mutation capability implemented.
- Merge/PR-administration scope creep.
- Bus coupling or event types appear.
- Use of the host gh OAuth token instead of the scoped PAT.

## 12. Shaper recommendation

**BET** — approved by the user 2026-12-21.
