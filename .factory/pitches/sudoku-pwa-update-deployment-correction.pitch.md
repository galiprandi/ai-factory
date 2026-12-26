# Correction: PWA update and deployment correctness

## Context

Production users may not receive newly deployed Sudoku versions in a normal mobile browser session. The user currently needs incognito mode to see the advance, which means the installed/normal browser path is serving stale application code.

Live evidence also shows a deployment completeness defect: `index.html` loads `generator.js`, but the deployed site currently returns 404 for `/sudoku/generator.js`. The deploy workflow assembles the Pages artifact with an explicit copy list, so runtime assets can be present in the repository and validated there while still missing from production.

This pitch is a targeted production correction, not the broader Sudoku architecture restructuring.

## What to build

1. **Complete deployment artifact**: every runtime asset required by `index.html`, `manifest.json`, and `service-worker.js` must be included in the GitHub Pages artifact. In particular `generator.js` must be deployed.
2. **Reliable update path**: a normal browser or installed PWA that already has an older version must receive a newly deployed version without incognito mode, manual cache clearing, or developer tools. Offline support must remain after a successful first load.
3. **Correct service-worker caching semantics**: the service worker must not unconditionally serve stale application shell files forever. Precaching must not accidentally reuse stale HTTP-cache entries while installing a new worker. Cache versioning/update behavior must not depend solely on a developer remembering to bump a manual constant.
4. **Update activation**: new service-worker versions must activate and control existing clients safely, without breaking an in-progress game unnecessarily. Builder may choose the exact lifecycle mechanism, but it must be explicit and auditable.
5. **Mechanical validation**: extend repository validation so artifact completeness is checked mechanically where feasible: runtime assets referenced by the HTML/manifest/service worker must either exist in the deploy copy list/artifact assembly logic or be covered by an equivalent automated artifact check. Validation must also check the service-worker implementation for the required update/caching primitives where feasible.
6. **Regression preservation**: difficulty selection, puzzle generation, smart highlighting, notes, mistake counting, timer, number pad, offline shell behavior, and existing visual design must remain intact.

## Acceptance criteria

- The deployed Pages artifact contains `generator.js` and every other runtime asset referenced by the app shell.
- A normal browser/PWA client with an older cached version can acquire a newly deployed version without incognito or manual cache deletion.
- The app still works offline after the current version has been successfully loaded once.
- `validate.sh` catches the class of omission that allowed `generator.js` to be absent from the deploy artifact.
- The solution does not weaken existing validation or remove PWA/offline support.

## Explicitly out of scope

- No broad game architecture restructuring.
- No visual redesign or new gameplay features.
- No push notifications, background sync, or update-notification UI unless strictly necessary for reliable activation.
- No persistence, undo/redo, hints, statistics, or dark mode work.
