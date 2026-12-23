# Claim: MP-19 stopped at credential boundary — validation bootstrap only

Builder implementation claim, not acceptance evidence. MP-19 is **not complete**. I stopped before ingesting imp01 or imp02 because a load-bearing input assumption is empirically false: the sops-decrypted factory PAT cannot write `galiprandi/ai-factory`.

## What was built/executed

1. Validation bootstrap was delivered as disclosed one-time setup on `galiprandi/ai-factory`:
   - PR #1: https://github.com/galiprandi/ai-factory/pull/1
   - squash merge on main: `662874846c8c1a16e38313d5925295caa7e0cae7`
   - PR-head workflow run `51322918449`: success on `f8bd96bd04e877834d80a97c3bd4f114922d2c68`
   - main push workflow run `51323055586`: success on `662874846c8c1a16e38313d5925295caa7e0cae7`
   - validation content: `validate.sh` plus `.github/workflows/validate.yml`; 454 tests green offline in CI and locally.
2. The local tree was explicitly synchronized after the merge with `git pull --ff-only` while no machinery was running: `2ad8ab0` → `6628748`.
3. The blocker was write-probed without exposing secret material:
   - PAT write probe against `galiprandi/sudoku`: ref creation succeeded and probe ref was deleted.
   - PAT write probe against `galiprandi/ai-factory`: HTTP 403 `Resource not accessible by personal access token`.

## Evidence locations

- `.factory/evidence/mp19/EXPERIMENT-ACCOUNT.md`
- `.factory/evidence/mp19/bootstrap-receipt.json`
- `.factory/evidence/mp19/pat-write-probe.json`
- `.factory/evidence/mp19/local-validation-after-bootstrap.txt`
- `.factory/evidence/mp19/main-workflow-runs.txt`
- `.factory/evidence/mp19/post-bootstrap-pull.log`
- `.factory/evidence/mp19/bus-tail-at-stop.txt`

## Chain-by-chain outcomes

- imp01: **not started**; no ingest, no job, no PR, no arbiter verdict.
- imp02: **not started**; no ingest, no job, no PR, no arbiter verdict.

The bus tail at stop still ends with MP-18 sudoku events; no MP-19 factory lifecycle events exist.

## Deviation

The bootstrap required broader operator setup than MP-16/17: because the PAT cannot write ai-factory, both setup commits were pushed through operator SSH and PR #1 creation/merge used operator `gh` authentication. This was used solely for the disclosed chicken-and-egg validation bootstrap, never inside factory machinery. No plaintext PAT was printed or written.

## Blocking defect

The user input states that the PAT has `Contents:rw` on both repositories, but the write probe disproves that for ai-factory. HTTP 200 repository reads are insufficient evidence because ai-factory is public. The adapter cannot push builder branches, open PRs, or execute machine merges against ai-factory with this PAT. Using the operator token inside the adapter would be credential substitution and would invalidate the experiment boundary.

Required resolution before MP-19 can continue: actually rescope the fine-grained PAT (or replace the sops-encrypted secret with the rescoped token) so `POST /repos/galiprandi/ai-factory/git/refs` succeeds, then rerun the write probe. Browser remediation was not available autonomously: the repo-isolated browser profile is not logged into GitHub, and programmatic login is forbidden.

## Claims explicitly not made

- No claim of MP-19 completion.
- No claim that self-modification lifecycle operation works.
- No claim that imp01/imp02 are implemented.
- No claim that README is updated for MP-19 self-modification operation.
- No acceptance claim; independent audit remains required for whatever portion is eventually completed.
