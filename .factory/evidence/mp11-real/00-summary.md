# MP-11 phase 2 — real evidence against galiprandi/sudoku

Executed 2026-12-21 with the user-provisioned fine-grained PAT (sops+age at
`~/secrets/ai-factory-github-pat`; Contents rw + Pull requests rw on
`galiprandi/sudoku`). The token value never appears in any artifact — every
file in this directory was byte-wise swept for both the plaintext token and
its base64 basic-auth transport encoding: zero occurrences (see
`18-global-credential-sweep.json`).

## Setup honesty note: the seed commit

The repository was completely empty (no branches, verified via API before
starting: zero branches, zero PRs). `prepare` handles this sanely — clone of
an empty repository succeeds, `empty_repository: true`, base SHA = the
well-known empty-tree SHA `4b825dc642cb6eb9a060e54bf8d69288fbee4904`
(artifact 01). However, a pull request requires a base branch, so `main` had
to exist. Interpretation decision: the initial seed commit is legitimate
fixture setup, not actor work, and it was pushed **through the adapter
itself** (never plain git with a manually decrypted credential) so that all
credential use stayed inside the adapter's redaction and hygiene machinery.
The seed commit is a single README commit authored by the evidence actor
identity; everything after it is the real actor-work cycle.

## Artifact index

| file | what it proves |
|---|---|
| 01-prepare-empty-repo.json | prepare against the real EMPTY repo: exit 0, empty_repository true, base_sha = empty tree, scan clean |
| 02-inspect-seed-pass.json | seed commit inspect: policy passes, 1 commit / 1 file |
| 03-push-seed-main.json | seed pushed to refs/heads/main (fixture setup, adapter-mediated) |
| 04-prepare-actor.json | fresh prepare on the now non-empty repo: base_sha = seed commit |
| 05-inspect-empty-diff.json | empty-diff detection: exit 2, violation rule `empty_diff` |
| 06-scan-actor-workdir.json | independent scan of actor workdir: zero token occurrences |
| 07-inspect-actor-pass.json | clean pass case: 2 actor commits (sudoku.py, test_sudoku.py), policy passed |
| 08-push-actor-branch.json | push of mp11/actor-sudoku-solver, force false |
| 09-open-pr.json | PR #1 created: https://github.com/galiprandi/sudoku/pull/1 |
| 10-open-pr-idempotence.json | re-run: already_existed true, same PR #1, no duplicate |
| 11-neg-denylist-push-refused.json | .github/workflows/ touch: exit 2, rule denylist_path, pushed false |
| 12-neg-authorship-push-refused.json | rogue author: exit 2, rule authorship_mismatch, pushed false |
| 13-neg-secret-push-refused.json | secret-shaped content: exit 2, 3 secret_pattern findings (private-key-block, aws-access-key-id, generic-secret-assignment); report carries only sha256 fingerprints, never the content |
| 14-remote-verification.json | API truth: remote has exactly main + mp11/actor-sudoku-solver; zero negative branches; exactly 1 PR, open |
| 15-redaction-real-api-error.stderr | REAL GitHub API 422 error body surfaced through the adapter: no token material |
| 16-redaction-proof.json | redaction proof: even a synthetic error embedding plaintext+base64 token is fully redacted; real stderr clean |
| 17-fail-closed-missing-secret.stderr | missing secret file: exit 3, no workdir created, nothing proceeds |
| 18-global-credential-sweep.json | byte-wise sweep of all evidence + all workdirs (incl. .git/) + git config layer: zero credential hits in either form |

## Observed key outputs

- PR: https://github.com/galiprandi/sudoku/pull/1 (OPEN — left open as
  evidence, not merged, per instructions)
- Branches on remote: `main`, `mp11/actor-sudoku-solver` — nothing else.
- Negative pushes never reached the remote (verified via API, artifact 14).

## Discrepancy found and fixed during phase 2

**Bug: git transport auth scheme.** The phase-1 implementation sent
`Authorization: Bearer <pat>` to the git smart-HTTP transport. Against real
GitHub this fails with HTTP 401 (`could not read Username`) — the API
accepts Bearer, but git-over-HTTPS requires Basic auth with the literal user
`x-access-token`. Empirically verified with curl-style probes before
fixing. Fix (small, in-scope, honestly reported):

- `ai_factory_github/secrets.py`: added `basic_auth_credential()` and
  `PatSecret.git_authorization_header`; redaction extended to cover the
  base64 basic-auth form in addition to plaintext/Bearer/userinfo forms.
- `ai_factory_github/adapter.py`: git env injection now uses the Basic
  header; `scan_workdir_for_credentials` now scans for BOTH the plaintext
  token and its base64 transport encoding (the encoding is credential
  material — strictly stronger invariant enforcement).
- `tests/test_github_adapter.py`: the credential-injection test updated to
  assert the corrected transport contract (plaintext token never in argv
  nor env-value; only the base64 form in the in-memory env).
- Offline suite re-run after the fix: 334/334 green.

No other discrepancies. Nothing required scope beyond the pitch.

## Evidence reproduction

See the README section "Phase-2 evidence procedure" — the artifacts here are
exactly its output, plus the global sweep (artifact 18) and the redaction
proof (artifact 16).
