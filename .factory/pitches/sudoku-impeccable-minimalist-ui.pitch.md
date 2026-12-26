# Pitch: install Impeccable and redesign Sudoku as a minimalist long-session instrument

## 1. Validated final objective

Install the current Impeccable skill into the Sudoku repository and use it, in ordered passes, to redesign the existing Sudoku interface as a quiet, minimalist, low-fatigue instrument for recurrent players who may spend hours in front of the screen.

The user explicitly chose to prioritize recurrent-user efficiency even when that sacrifices first-time-user handholding. This is a deliberate product tradeoff, not a license to make the game inaccessible or incomprehensible. New users may receive less guidance and may need to infer or open help, but the interface must remain understandable, keyboard/screen-reader accessible, and mechanically usable.

## 2. Binding user-approved product direction

- Primary user: recurrent player already familiar with Sudoku, often on mobile/PWA, playing repeated or long sessions.
- Design posture: minimalist, quiet, restrained, low visual fatigue, board-first.
- Recurrent-user efficiency wins over first-time-user explanation when they conflict.
- First-time-user handholding may be reduced, hidden, compressed, or moved behind secondary disclosure.
- Accessibility, focus visibility, keyboard operation, screen-reader names, readable contrast, and touch ergonomics are still non-negotiable.
- No dark mode in this pitch; dark mode remains separate previously built/stale work.
- No new gameplay features.

## 3. Security-approved Impeccable installation

The user was shown that `npx skills add pbakaus/impeccable` is blocked by the registry audit because Socket reports a critical `gptAnomaly` finding and Snyk reports medium risk. The user explicitly chose `--bypass-audit` after being informed.

Install Impeccable project-locally using the user-approved command path:

```bash
npx -y skills add pbakaus/impeccable --bypass-audit --copy --yes
```

The currently verified upstream commit is `a80f04681feabc9dc5da8b0658a6abe35dc14d3d`. The resulting `skills-lock.json` must record that commit. If the installer resolves a different upstream commit, do not silently use it; either install exactly the approved commit or stop through the builder escalation path.

The installed skill and lockfile are non-runtime agent tooling. They must not be added to the deployed app shell or the GitHub Pages runtime artifact.

## 4. Required ordered Impeccable passes

After installation, run the Impeccable context command once as directed by the skill, then use the skill documentation for these passes in this order. These are documented agent passes, not merely keyword mentions:

1. **init** — create `PRODUCT.md` with the confirmed product truth above. Do not invent aesthetic facts; record the recurrent-user tradeoff explicitly.
2. **document** — capture the current visual baseline in `DESIGN.md` before changing it.
3. **critique** — critique the existing UI using the skill's evidence-based method. If the full subagent/browser path is unavailable in the builder environment, use the skill's documented degraded/delegated path and mark it accurately.
4. **shape** — produce a compact implementation brief from the already-approved user direction in this pitch. Do not stop to re-ask questions answered here.
5. **distill** — remove or compress visual and instructional noise; make only elements that earn their place survive.
6. **layout** — establish board-first hierarchy, compact controls, stable muscle-memory placement, and long-session ergonomics.
7. **typeset** — improve typography for calm extended reading/play using system fonts only.
8. **adapt** — optimize responsive/mobile behavior, especially one-hand mobile/PWA use and board/pad visibility.
9. **clarify** — compress UX copy; preserve essential meaning while reducing newcomer-oriented verbosity.
10. **harden** — cover real states and edge cases without adding feature scope.
11. **audit** — run the skill's technical accessibility/performance/responsive audit path as far as the environment permits.
12. **polish** — final quality pass across the whole path, using the skill's detector/instrument guidance where available.

The builder may merge trivially overlapping edits, but the passes must remain sequential in reasoning and evidence. The final completion report and commit history or `.impeccable/pass-log.md` must make the pass sequence auditable: what each pass changed, what evidence it used, and what was intentionally rejected.

## 5. Design outcomes required

The redesign must move the interface toward a quiet instrument rather than a tutorial page:

1. **Board-first mobile composition**: on a 390px-wide mobile viewport, the board must visually dominate the first screen. Verbose instructions must not consume the prime vertical area.
2. **Input efficiency**: the number pad and erase control must remain immediately visible or nearly visible after the board in normal mobile use, with stable placement that supports muscle memory.
3. **Compressed chrome**: New game, difficulty state, notes, mistakes, and timer should become compact, quiet interface elements rather than large competing blocks.
4. **Reduced instructional weight**: long explanatory copy must be shortened or moved behind secondary disclosure. Do not keep the current large multi-line instruction block as a primary visual element.
5. **Low fatigue visual language**: use a restrained neutral system, muted surfaces, calm spacing, and one restrained accent language. Avoid saturated decorative color and visual noise. Do not use external font or image assets.
6. **State clarity**: selected cell, peers, same-value matches, conflicts, correct/error entries, notes, completion, mistakes, and disabled states must remain distinguishable after the visual redesign.
7. **Stable recurrent-use geometry**: controls should not move around as state changes. Avoid motion, animation, or delight effects that would become tiring over repeated use.
8. **New-user sacrifice is bounded**: it is acceptable for instructions to be secondary/compact; it is not acceptable for controls to be unlabeled, invisible, inaccessible, or impossible to understand mechanically.

## 6. Hard implementation constraints

- Do **not** touch `.github/workflows/` or any workflow file.
- Do **not** introduce a framework, bundler, npm dependency, external font, external image, or network-loaded runtime asset.
- Do **not** add runtime files that are not already covered by the existing deployment artifact contract. Runtime changes should be confined to existing deployed files such as `index.html`, `style.css`, `app.js`, `puzzle.js`, `service-worker.js`, `manifest.json`, and existing icons unless no runtime change is needed in some of them.
- Preserve the tactical cache/update correction. Do not regress service-worker update behavior, offline behavior, or deployment completeness validation.
- Preserve gameplay behavior: generated puzzles, difficulty selection/new-game flow, notes mode, mistake counting/game over, timer, keyboard input, number pad, erase, restart, smart highlighting, conflicts, accessibility labels, and PWA behavior.
- Do not implement dark mode, persistence, undo/redo, automatic notes, hints, statistics, or architecture restructuring.
- Do not use redesign as an excuse to add promotional copy, decorative illustrations, gradients, glassmorphism, heavy animation, or visual spectacle.

## 7. Explicit rejection criteria

Reject if any of these occur:

- Impeccable is not installed project-locally or `skills-lock.json` does not record the approved commit.
- The builder merely mentions the pass names without reading/following their reference documents and producing auditable pass evidence.
- The visual result remains dominated by newcomer instructions rather than the board.
- The redesign increases visual noise, saturated chrome, animation, or stimulation unsuitable for long sessions.
- Recurrent-use input geometry becomes unstable or less efficient.
- New runtime assets are added outside the existing deployment contract or `.github/workflows/` is touched.
- Accessibility, keyboard operation, focus visibility, contrast, screen-reader naming, or touch-target quality regresses.
- Any gameplay, offline/PWA, smart-highlighting, difficulty, notes, timer, or deployment/cache behavior regresses.
- `./validate.sh` is not green.

## 8. Empirical done criteria

Done means all of these are observable:

1. `.agents/skills/impeccable` and `skills-lock.json` exist in the Sudoku repository with the approved pinned commit.
2. `PRODUCT.md` records the recurrent-user/minimalist product truth and the intentional newcomer-handholding tradeoff.
3. `DESIGN.md` documents the resulting visual system, not only the old baseline.
4. Ordered pass evidence exists for init, document, critique, shape, distill, layout, typeset, adapt, clarify, harden, audit, and polish.
5. Mobile and desktop evidence show a quieter board-first interface with compressed chrome and reduced instructional weight.
6. Existing validation passes and the production deployment contract remains intact.
