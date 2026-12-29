# 2026-12-29T11:20Z — Consolidation: main as single updated branch, both repos

User-ordered housekeeping: clean unused branches, push pending changes, leave main as the only updated branch in both ai-factory and sudoku.

## Recoverability

Full pre-cleanup branch inventory (name → sha) recorded in `20261229T112000Z-branch-inventory-before-cleanup.txt` in this directory. Any deleted branch is restorable from its sha within the host's and GitHub's object-retention windows.

## What was consolidated

- Local `penguin` contained origin/main fully (fast-forward possible). Pushing penguin→main upstreams: operator journal memory, pitch files, improvement backlog, scaffolds (builder timeout 7200, pids 1024, docker `--init`, chromium image baseline), AGENTS routing, reactor custody script. This permanently converges the sync divergence: the running factory's configuration becomes the upstream truth, ending the era of local-only operational scaffolds.
- The MP-31 operator hotfix is absent from the consolidated result by design — the proper fix superseded it.

## Branches/PRs closed as superseded or stale

- ai-factory: 6 delivery branches (merged or abandoned, including PR #6 wrong-base MP-31 chain); the remote `penguin` branch (redundant after consolidation).
- sudoku: PR #46 (chrome v1 delivery — superseded by merged v2), PR #44 (impeccable recovery — already merged), PRs #37–41 (stale conflicted features — re-dispatch plan is fresh factory rebuilds, the branch shas remain recoverable), PR #24 (ancient MP-25 test artifact); all ai-factory/* delivery branches.
