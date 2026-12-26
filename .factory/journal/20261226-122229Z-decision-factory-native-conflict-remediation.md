---
type: decision
created_at: 2026-12-26T12:25:00Z
author: operator
tags: [operations, merge-conflict, factory-native-remediation, stress-round, user-direction]
related: [20261226-115955Z-evidence-merge-conflict-correction-emulation.md]
supersedes: null
---

# Decision: use factory-native re-entry for conflicted Sudoku work

## User direction

The user corrected the remediation approach: do not fix Sudoku conflicts operator-side; create a micro pitch or issue and let the factory resolve the work.

## Actions taken

- The manual correction-emulation experiment for smart highlighting was withdrawn before any corrected commit was pushed.
- The conflicted smart-highlighting chain rooted at audit `76bf88ee-3beb-4659-b1f9-4aca77b267b3` was marked `operator-abandoned` in local scheduling state only. Backup: `.factory/dispatcher-state/stress-mobile/dedup-store.pre-operator-abandon-smart-conflict-1798287461.json`.
- A local diagnostic hotfix to the factory delivery layer was started to understand the deterministic policy failure, then reverted before use or commit. No runtime source change remains in the working tree.
- A fresh micro pitch was written at `.factory/pitches/sudoku-smart-highlighting-reentry-post-difficulty.pitch.md` and submitted to intake as event `b498946f-55c1-4b65-8e7d-4fc70f18e417`, offset 229. It explicitly requires a fresh implementation against current main and forbids dependence on the stale branch.

## Technical evidence preserved

The failed correction emulation exposed a real factory capability gap: correction delivery anchors its deterministic diff base before the agent runs. If the agent integrates a newer main into a continuation branch, commits that already belong to main can enter the stale diff range and violate exact-authorship policy even though they are not actor-authored new work. This deserves a separately shaped factory improvement; it must not be patched operator-side outside the pitch workflow.

## Operational consequence

The remaining unmerged Sudoku PRs from the stale pre-difficulty batch should not be audit-remediated into merges merely because their implementations exist. They are integration branches based on an obsolete main. The safe product path is fresh, sequential factory re-entry against the evolving main, with dependencies paced explicitly until MP-28 exists.
