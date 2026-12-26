# Evidence: MP-28 merged and cache correction policy containment

Timestamp: 2026-12-26T16:15Z-16:31Z
Type: evidence / operational containment / user decision

## MP-28 completion

- MP-28 audit completed with verdict `pass` in audit completion event `0e92f67d-7dfb-4aa7-9d40-b9ef9a406906`.
- The first merger run hit transient LiteLLM free-tier rate limits and escalated as intervention request `816798f1-9f17-496f-aaf2-2d477b1f9fc0`.
- Operator resolution `94490c71-99a4-45d7-8754-9eec3e81e479` approved one controlled re-dispatch after the advertised reset.
- Merge completion event `746f540b-f38d-4f1c-911c-faec74933c4b` merged ai-factory PR #4.
- Merge commit: `c1973f90e02b381db782452b2187e48c9cc0c4ef`.

## Workflow-policy collision in the first cache/deploy correction

The first cache/deploy correction pitch (`5013b075-4fb6-4514-8de6-8c16dab2bc3e`) was buildable and produced build trigger `f92843e9-02d0-4af3-951e-615dee70f412`.

The first builder implemented a plausible correction, including changes to the GitHub Pages deployment workflow. Delivery failed mechanically with:

`policy-violation: push refused: deterministic diff policy did not pass (1 violation(s))`

The exact violating rule was not surfaced in the dispatcher error, but the deterministic policy tests establish that `.github/workflows/` is denylisted, and the builder's final report explicitly said it modified `deploy.yml`. This is therefore a real policy/capability collision, not a transient failure.

## User decision and containment

The user chose: tactical production correction first, then the workflow-capability/architecture improvement later.

Because the original pitch required a workflow change under the obvious implementation path, its retries were deterministically doomed or at least misleading. The chain was explicitly marked `operator-abandoned` in local scheduling state to prevent further wasted retries.

- Abandoned build trigger: `f92843e9-02d0-4af3-951e-615dee70f412`
- Backup before mutation: `.factory/dispatcher-state/stress-mobile/dedup-store.pre-cache-policy-abandon-1798302301.json`
- The dispatcher was restarted after the containment mutation.
- No product or runtime implementation was manually patched or pushed.

## Tactical replacement

A tactical pitch was shaped at `.factory/pitches/sudoku-pwa-cache-tactical-correction.pitch.md` with a binding constraint not to touch `.github/workflows/`.

It was submitted to intake as event `13113ddf-abaf-43e8-88fd-a3c3850db461` at offset 243.

## Registered friction

This incident adds two improvement items:

1. workflow-capability design: the factory needs a safe, explicit way for user-approved pitches to authorize deployment/workflow changes;
2. policy observability: delivery errors must surface the exact deterministic policy violations instead of only a count.
