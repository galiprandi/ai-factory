# Correction: tactical PWA cache and deployed-runtime repair

## Context

Production users may not receive newly deployed Sudoku versions in a normal mobile browser session. The user currently needs incognito mode to see progress, which means the normal/installed browser path is serving stale application code.

There is also a live deployment completeness defect: `index.html` loads `generator.js`, but the deployed site currently returns 404 for `/sudoku/generator.js` because the existing GitHub Pages artifact copy list does not include it.

The first factory correction attempt exposed a binding factory constraint: builders are not allowed to modify `.github/workflows/`. The user chose a tactical correction first, with a separate factory capability improvement later. Therefore this pitch deliberately avoids workflow changes.

This pitch supersedes the abandoned pitch `Correction: PWA update and deployment correctness` for implementation ordering. It is still a targeted production correction, not the broader architecture restructuring.

## Binding constraint

Do **not** add, modify, rename, or delete any file under `.github/workflows/`. The factory deterministic delivery policy currently forbids workflow changes, and this pitch must be implementable under that policy.

## What to build

1. **Repair the deployed runtime without workflow edits**: eliminate the undeployed `generator.js` runtime dependency by consolidating the generator functionality into an already deployed runtime file, preferring `puzzle.js` when coherent. After the change, every script/runtime asset referenced by `index.html`, `manifest.json`, and `service-worker.js` must already be included by the existing deploy artifact copy list.
2. **No undeployed runtime references**: `index.html` must not reference `generator.js` or any other runtime asset absent from the existing deployment artifact. Do not leave duplicate or divergent copies of generator logic behind.
3. **Reliable update path**: a normal browser or installed PWA that already has an older version must be able to acquire a newly deployed version without incognito mode, manual cache clearing, or developer tools. It is acceptable for the already-installed old client to require an ordinary reload/navigation after the browser updates the service worker; it must not require cache deletion.
4. **Correct service-worker caching semantics**: the service worker must not unconditionally serve stale application shell files forever. Use network-first or an equivalent revalidating strategy for application shell/runtime assets, with cache fallback sufficient to preserve offline play after a successful first load.
5. **Safe precaching**: precache population must not accidentally reuse stale HTTP-cache entries while installing a new worker. Use explicit request/cache semantics such as `cache: "reload"` or an equivalent mechanism.
6. **Service-worker update lifecycle**: registration/update behavior must be explicit and auditable. Where supported, registration should reduce HTTP-cache interference with service-worker update checks. Preserve safe activation without unnecessarily disrupting an in-progress game.
7. **Mechanical validation**: extend repository validation to catch this class of production omission without modifying workflows. Validation must mechanically verify that runtime assets referenced by the app shell are included in the existing deploy artifact copy list or are otherwise deployable under the current workflow, and must check the service-worker update/caching primitives where feasible.
8. **Regression preservation**: difficulty selection, puzzle generation, smart highlighting, notes, mistake counting, timer, number pad, offline shell behavior, and existing visual design must remain intact.

## Acceptance criteria

- Production deployment no longer needs a separate `/sudoku/generator.js` object because all runtime dependencies are included in the existing artifact contract.
- A normal browser/PWA client with an older cached version can acquire newly deployed code through ordinary browser use/reload, without incognito or manual cache deletion.
- Offline play still works after the current version has been successfully loaded once.
- `validate.sh` catches references to runtime assets that are absent from the deployable artifact contract.
- No file under `.github/workflows/` is changed.
- Existing gameplay and visual behavior remain intact.

## Explicitly out of scope

- No workflow-policy/capability redesign in the factory.
- No broad game architecture restructuring.
- No visual redesign or new gameplay features.
- No push notifications, background sync, or update-notification UI unless strictly necessary for reliable activation.
- No persistence, undo/redo, hints, statistics, or dark mode work.
