# 2026-12-31 — INCIDENT: main force-push wiped the MP-30 merge

## Facts (verified from object store + reflog)

- 23:02:27Z: merger squash-merged PR #19 server-side (0d53eea, committer GitHub). Main contained all MP-30 work.
- 23:08:13Z: a push from THIS workspace carried journal commit 62d683c (committed locally 3s earlier) onto main. Since 62d683c does not descend from 0d53eea, this push MUST have been forced. It rewrote main to a line lacking the MP-30 merge.
- Current main is missing 12 commits of MP-30 work (entire provisioner + extra_hosts + harness + evidence). All content survives in the object store, reachable via 0d53eea.
- Everything else (lifecycle refactor 5257669, guidance channel, typo, offsets) is present in current main.
- I cannot verify who ran the force-push (shell history unavailable; this workspace is shared with the second operator). The commit it carried is mine. Rule violated either way: NEVER force-push main.

## Consequence

- Packaging-fix pitch (5b498367) correctly judged not-buildable by the gatekeeper: its base assumption (MP-30 in main) is false in reality. The gatekeeper caught repository truth drift — the machinery worked.
- The bus believes MP-30 merged (merge.completed published). Restoring main realigns reality with the bus.

## Remediation (proposed, awaiting user approval)

git cherry-pick 0d53eea onto current main — diff applies cleanly (no provisioner paths exist in current main), no history rewrite, fast-forward push. Then re-submit the packaging-fix pitch.
