---
type: evidence
created_at: 2026-12-26T11:59:55Z
author: operator
tags: [operations, merge-conflict, correction-loop, stress-round, dispatcher]
related: [20261226-081346Z-evidence-stress-abandon-redispatch-containment.md, 20261226-043507Z-findings-stress-mobile-round-1.md]
supersedes: null
---

# Evidence: manual emulation of merge-conflict correction loop

## Context

After difficulty selection (PR #36) merged, smart highlighting (PR #37) passed semantic audit but could not merge because its branch had been built on the pre-difficulty main. The merger repeatedly failed with GitHub HTTP 405 “Pull Request has merge conflicts”. The current merger treats this as a generic job failure and retries the same doomed merge; it has no conflict-correction path.

## Operator action

With no job running, the dispatcher was stopped and the local scheduling store was backed up to `.factory/dispatcher-state/stress-mobile/dedup-store.pre-conflict-correction-1798286277.json`. The merger record for audit event `76bf88ee-3beb-4659-b1f9-4aca77b267b3` was manually transformed into a builder correction dispatch using the same record shape the supported CI-failure correction path uses.

The correction instructs the builder to continue branch `ai-factory/aed21144-a6b7-4a90-8ea5-07512611700c`, integrate current main, preserve both difficulty selection/new-game flow and smart highlighting, resolve the conflict coherently, and commit corrective work. The dispatcher was restarted and the correction builder launched.

## Interpretation

This is operational emulation, not a factory semantic fix and not bus-history modification. The incident demonstrates a concrete missing lifecycle cell: merge conflicts after a passing audit should feed the bounded correction loop on the same branch rather than retrying the merge unchanged or requiring human abandonment.
