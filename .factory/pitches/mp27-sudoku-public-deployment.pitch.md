# Pitch: MP-27 — sudoku goes live: public repo + GitHub Pages deployment

## 1. Validated final objective

The experiment's target project becomes publicly usable: sudoku transitions from private to public on GitHub (after a full-history credential sweep), and a validation-gated GitHub Actions deployment publishes the PWA to GitHub Pages on every merge to main. The game is playable at its public URL, verified empirically. The builder is explicitly authorized — scoped to this pitch — to mutate repository settings via API.

## 2. Problem and evidence

The factory has merged 20+ pull requests into sudoku but the game exists nowhere usable — no URL, no deployment, private visibility. Meanwhile ai-factory's public evidence links to sudoku PRs that no external reader can open, weakening the experiment's public-verifiability ethos. Facts verified during shaping: the PWA is static at repo root (no build step), the factory token has admin permissions on the repo, validate.yml CI exists. Round decisions journalized 2026-12-26: public repo, traditional MP construction, settings mutation authorized, Actions-based deployment.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Pre-publication credential sweep**: full-history scan of sudoku (all commits, all files) for secrets/tokens/credentials before visibility change — evidence committed in ai-factory. Any hit stops the line for human adjudication; zero hits proceeds.
2. **Repository goes public**: visibility change executed via API (authorized settings mutation). Documented in the claim with before/after state.
3. **Deployment workflow**: `.github/workflows/deploy.yml` in sudoku — on merge to main, run validation gate (validate.sh must pass), assemble the publishable artifact (site files only — not validate.sh/verify.js/proof files/dev tooling), deploy to GitHub Pages using the official actions. Workflow permissions minimal-necessary.
4. **Pages enablement**: source switched to GitHub Actions via API (authorized settings mutation).
5. **Live verification**: after first deployment, the public URL serves the game — verified empirically with real HTTP evidence (status, content markers of the actual game, service worker/manifest reachable). The game loads as a functional PWA.
6. **Documentation**: sudoku README gains the public URL and play instructions; ai-factory README/journal references updated where relevant.
7. Regression: sudoku validate.sh and verify.js green; existing validate.yml CI unaffected; ai-factory regression untouched (no factory runtime changes expected — this MP is target-repo work).

## 4. High-level conceptual solution

The target project graduates from test fixture to publicly usable artifact. Static site + Actions deployment = the merge itself becomes the release. Every future factory-merged improvement goes live automatically — closing the loop between factory output and user-visible value.

## 5. Included scope

- Credential sweep, visibility change, Pages enablement, deploy workflow, live verification, documentation in both repos.
- First deployment execution and its evidence.

## 6. No-gos

- No visibility change before the credential sweep completes clean — order is mandatory.
- No deployment of dev tooling (validate.sh, verify.js, intake proof files, .github internals) as part of the public site artifact.
- No custom domain, no HTTPS configuration beyond GitHub defaults — scope is the default github.io URL.
- No changes to game logic/UI in this MP — deployment only; gameplay improvements are separate future work items.
- No broad permission grants — the settings mutation authorization covers exactly: visibility change + Pages source configuration in galiprandi/sudoku. Nothing else.
- No ai-factory runtime changes — if the builder finds factory-side work is needed, stop and report.

## 7. Critical constraints

- The deploy workflow must not weaken validation: deployment happens only after validation passes; a failing validation blocks publication.
- Workflow token permissions minimal-necessary (pages write, id-token for deployment) — documented.
- Public repo hygiene now applies to sudoku permanently: the sweep evidence and the go-public decision journalized in ai-factory.

## 8. Builder freedoms

- Workflow implementation details (artifact assembly method, action versions within the 7-day-plus maturity policy).
- Whether game metadata/manifest need adjustment for correct PWA behavior at the github.io path (subpath hosting affects service worker scope — if adjustment is needed it IS in scope as deployment correctness, despite the no-game-logic-changes rule).
- Evidence format.

## 9. Rabbit holes and unknowns

- PWA at subpath: GitHub Pages project sites serve at /sudoku/ — service worker scope, manifest start_url, and relative paths may need adjustment; a PWA that installs broken is a deployment defect.
- Pages propagation/ TLS timing — first deployment may take minutes to become reachable; verification must be patient but bounded.
- The validate.yml CI and deploy.yml relationship (duplicate validation vs reuse) — builder judgment, but no validation weakening.

## 10. Rejection criteria

Audit rejects if: visibility changed before or without a clean sweep; the public site serves dev tooling or internal files; deployment bypasses the validation gate; the live URL evidence is missing or doesn't show the actual playable game; the settings mutation exceeded its authorization scope; game logic changed; validation weakened in any file.
