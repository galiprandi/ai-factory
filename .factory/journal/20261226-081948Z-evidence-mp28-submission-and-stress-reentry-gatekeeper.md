---
type: evidence
created_at: 2026-12-26T08:19:48Z
author: shaper
tags: [mp28, reactor, stress-round, gatekeeper, intake]
related: [20261226-080536Z-decision-mp28-bet-approved.md, 20261226-081346Z-evidence-stress-abandon-redispatch-containment.md]
supersedes: null
---

# Evidence: MP-28 submission accepted as buildable; stress re-entry gatekeeper outcomes

## MP-28 submission

The MP-28 event-driven Reactor pitch was submitted to operational intake as `ai_factory.intake.submitted.v1` event `b2c98009-f6d7-4985-a6ec-b68542d3daef` at topic offset 193. The gatekeeper judged it `buildable` in verdict `e636cbd6-cffb-462b-aaa0-39631d03cda0`, producing positive construction trigger `ff5ff383-608f-459a-b33f-771149d9bf78` at offset 209.

Because the dispatcher is strictly serial and stress-round re-entry pitch triggers were already ahead in bus order, MP-28 construction is queued behind the buildable Sudoku re-entry work. Submission and positive intake verdict are facts; implementation is not yet evidence.

## Stress re-entry gatekeeper outcomes observed

Buildable and positive-triggered:

- difficulty selection re-entry;
- smart highlighting re-entry;
- undo/redo re-entry;
- automatic notes re-entry;
- hints re-entry;
- dark mode re-entry.

Terminally not-buildable in this round:

- persistence re-entry, because it assumed difficulty selection/new-game flow not yet present in repository reality;
- statistics re-entry, because it assumed both difficulty selection and persistence machinery not yet present.

The negative verdicts carried specific repo-grounded feedback. This is direct evidence for the dependency problem MP-28 is intended to solve: the rejections were correct, but re-entry currently requires external custody.

## Operational state

The operational dispatcher was restarted without `--start-at-end` after local containment of abandonment-resolution redispatch noise. It is running the queued work serially.
