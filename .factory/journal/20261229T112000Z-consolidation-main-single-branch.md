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

## Execution result (11:35Z)

- Fast-forward push `penguin → main` (`b413c00..9467393`): journals, pitches, backlog, scaffolds now upstream truth.
- Local checkout switched to `main` tracking `origin/main`; local `penguin` deleted. The running factory's workspace path unchanged; no restart needed for the branch rename.
- ai-factory: PR #6 closed as abandoned; 6 delivery branches + remote `penguin` deleted. Only `main` remains.
- sudoku: 8 open PRs closed with documented reasons (#46/#44 superseded, #37–41 stale-for-rebuild, #24 ancient); **45 delivery branches deleted, zero failures**. Only `main` remains.
- End state verified: both repos have exactly one branch (main); the factory kept running throughout (MP-30 chain unaffected — builders clone fresh from the consolidated main).

## Final sweep (11:40Z)

- sudoku leftovers beyond the delivery-branch pattern: `mp27-deploy-workflow` (merged, deleted), `factory-setup/validation-bootstrap` (unmerged era artifact, sha `dfab0151e3ed549860265ffcd818d56668a67995`, deleted per user directive), `mp11/actor-sudoku-solver` (unmerged era artifact, sha `09e96efecb69b014b9b13afb406ecb6bcc844b46`, deleted per user directive).
- Local `master` (initial commit, fully contained in main) deleted.
- Verified end state: ai-factory = main only; sudoku = main only; local checkout = main tracking origin/main.
