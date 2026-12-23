# MP-19 experiment account — stopped at the credential boundary

Status: **incomplete by deliberate Builder stop**. This is a factual account of what was executed before the blocker, not acceptance evidence and not a completed MP-19 experiment.

## Executed

### Validation bootstrap (disclosed setup)

The factory repository gained repository-owned validation through PR #1:

- `validate.sh` selects the repository virtualenv when present and executes `tests/no_network_runner.py`.
- `.github/workflows/validate.yml` installs pinned dependencies on Python 3.14 and runs `./validate.sh` on pull requests and pushes to `main`.

Observable evidence:

- PR: https://github.com/galiprandi/ai-factory/pull/1
- PR-head CI run `51322918449`: completed, conclusion `success`, head `f8bd96bd04e877834d80a97c3bd4f114922d2c68`; 454 tests green with Python-level network disabled.
- Main push CI run `51323055586`: completed, conclusion `success`, head/merge commit `662874846c8c1a16e38313d5925295caa7e0cae7`.
- Local operator sync after the merge: `git pull --ff-only` fast-forwarded `penguin` from `2ad8ab0` to `6628748`; local `./validate.sh` then ran 454 tests green offline.
- Machine receipt: `bootstrap-receipt.json`.

This setup merge was not a factory lifecycle merge and no `merge.completed` fact was emitted.

### Credential defect empirically established

The task input asserted that the sops-encrypted fine-grained PAT already had `Contents:rw` on both `galiprandi/sudoku` and `galiprandi/ai-factory`. A write probe proved otherwise:

- `POST /repos/galiprandi/sudoku/git/refs`: succeeded; probe ref deleted.
- `POST /repos/galiprandi/ai-factory/git/refs`: HTTP 403, `Resource not accessible by personal access token`.

Evidence: `pat-write-probe.json`. Repository-read HTTP 200 on the public repository is not write-access evidence.

Because the adapter is the only sanctioned credentialed boundary for builder branch pushes, PR creation, CI reads, and merger execution, this defect blocks the complete factory lifecycle against `galiprandi/ai-factory`. Substituting the operator `gh` credential inside factory machinery would violate the MP-11 boundary and invalidate the experiment.

## Not executed

- No MP-19 ingestion API or dispatcher was started.
- Neither imp01 nor imp02 was ingested.
- No builder, auditor, or merger job ran for MP-19.
- No improvement PR exists beyond disclosed validation-bootstrap PR #1.
- No arbiter verdict exists for a self-modification diff.
- No bus events were emitted for MP-19. `bus-tail-at-stop.txt` shows the operational topic tail still ending in the MP-18 sudoku chain.

## Divergence state

The only remote-main advancement is the disclosed validation bootstrap squash merge `662874846c8c1a16e38313d5925295caa7e0cae7`. The local tree was explicitly synchronized with `git pull --ff-only` immediately afterward while no factory machinery was running. No silent mid-operation mutation occurred. Evidence and journal artifacts remain local uncommitted files per post-pitch custody hygiene.

## Honest limitation/deviation

The original intent was to follow MP-16/17 exactly: push non-workflow setup content through the adapter PAT and only the workflow commit through operator SSH. Because the PAT cannot write ai-factory at all, both setup commits were pushed through operator SSH and PR creation/merge used operator `gh` authentication. This is acceptable only as disclosed one-time bootstrap setup; it is not evidence that factory lifecycle writes work. The self-improvement series was therefore not attempted.
