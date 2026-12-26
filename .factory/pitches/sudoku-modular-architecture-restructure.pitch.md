# Pitch: modular Sudoku architecture for low-conflict feature growth

## 1. Validated final objective

Restructure the Sudoku PWA so future features can be added in isolated modules with stable contracts instead of repeatedly editing the same small set of global files. The target architecture must reduce routine merge conflicts and validation-script conflicts while preserving current gameplay, visual behavior, offline/PWA behavior, and deployment correctness.

This is an architecture restructuring pitch, not a feature batch and not a visual redesign.

## 2. Problem and evidence

The current application has grown organically into conflict-prone integration points:

- `app.js` mixes mutable game state, Sudoku rules, rendering, DOM construction, input handling, notes, mistake counting, timer, number pad, difficulty selection, new-game flow, and highlighting.
- `validate.sh` accretes feature-specific grep-like validation blocks, making validation itself a merge-conflict magnet.
- `index.html`, `service-worker.js`, deployment assembly, and validation all act as manual central registries that every feature must touch.
- The stress round showed the cost: independently correct features built in parallel became stale or conflicted because they all modified the same global implementation and validation surfaces.
- Accidental experiment/proof artifacts at the repository root indicate missing hygiene boundaries between runtime assets, tests, and evidence residue.

The desired direction is not merely “more files”. It is a coherent architecture where core rules are independent of the DOM, feature behavior is isolated, composition is explicit, and validation scales by discovery/convention rather than central editing.

## 3. Appetite: scope budget

Exactly these observable outcomes:

1. **Behavior parity**: existing gameplay remains functionally intact: generated puzzles, difficulty selection/new-game flow, notes mode, mistake counting/game over, timer, keyboard and number-pad input, erase, smart highlighting, conflicts, restart, and PWA/offline behavior.
2. **Domain core isolated**: game state transitions and Sudoku rules are implemented in DOM-independent modules. Core logic must be testable in Node without a browser.
3. **Thin composition root**: browser startup wiring is small and explicit. It composes state, capabilities, and UI modules rather than containing feature logic.
4. **Feature-oriented boundaries**: related behavior is grouped into cohesive modules or feature folders with narrow public contracts. Cross-feature reaching into mutable internals is prohibited.
5. **UI rendering separation**: DOM construction/rendering/input adapters are separated from domain state transitions. Render logic derives from state rather than being the source of truth.
6. **Validation architecture scales**: `validate.sh` becomes a stable orchestrator. Feature/module tests live in conventional locations and are discovered or invoked uniformly. New features should normally add their own test files rather than edit central validation logic.
7. **No application build framework**: keep the project dependency-light and static. Use native JavaScript modules and Node's built-in test capabilities; do not introduce Vite, React, TypeScript, a bundler, or a framework in this pitch.
8. **Deployment/PWA integration preserved**: file moves or module layouts must remain compatible with the corrected deployment/update path. Runtime asset inclusion must be systematic rather than fragile manual enumeration wherever feasible.
9. **Repository hygiene**: runtime assets, tests, validation helpers, and documentation are clearly separated. Obvious accidental experiment/proof residue is removed if it is not part of the runtime or documented test suite.
10. **Regression validation**: existing validation plus new module tests pass; `./validate.sh` remains the entrypoint and is green.

## 4. High-level conceptual solution

Use a small layered architecture:

- **Core/domain**: puzzle generation, rules, state transitions, mistakes, notes, conflicts, completion, timer semantics as pure or mostly pure logic.
- **Application services/composition**: create/reset game state, wire actions, coordinate feature capabilities.
- **UI adapters**: board, number pad, controls, difficulty picker, messages, timer display, highlighting projection.
- **Feature modules**: cohesive capabilities with narrow public interfaces and their own tests.
- **Static composition**: native ES modules loaded by the browser, with no build framework.

The exact file names and module boundaries are builder freedom, but the separation properties are binding and must be mechanically or empirically demonstrable.

## 5. Included scope

- Restructuring existing implementation into the architecture described above.
- Moving or splitting existing tests/validation into a scalable structure.
- Updating deployment/service-worker references only as needed for the new file layout while preserving the update/caching correction.
- Updating README development/architecture documentation.
- Removing accidental non-runtime experiment residue when clearly not part of the product or validation suite.

## 6. No-gos

- No new gameplay features.
- No visual redesign, design-system work, dark mode, animations, or UX copy changes beyond what is necessary for parity.
- No framework, bundler, TypeScript migration, React/Vite/npm dependency introduction, or backend service.
- No persistence, undo/redo, hints, automatic notes, or statistics implementation in this pitch.
- No weakening of deployment validation, service-worker update correctness, offline behavior, accessibility, or existing mechanical validation.
- No big-bang rewrite that loses existing behavior or relies on manual operator fixes.

## 7. Critical constraints

- Preserve public behavior exactly unless a difference is explicitly justified as an internal cleanup with no user-visible effect.
- Core domain modules must not import DOM/browser globals.
- UI modules must not become hidden owners of authoritative game state.
- Feature tests must exercise real behavior, not only file presence or grep patterns.
- Validation must remain deterministic and fast enough for CI.
- Every runtime asset required by the new module graph must be deployable and cacheable through the existing PWA/deployment machinery.

## 8. Builder freedoms

- Exact module names/folder layout.
- Exact state representation and event/update mechanism, provided boundaries remain narrow and testable.
- Whether highlighting is a projection module, feature module, or part of board rendering, provided it does not re-create a god file.
- Exact test organization using Node built-ins.
- Exact documentation format.

## 9. Explicit rejection criteria

Reject if any of these occur:

- a single implementation file still concentrates most game state, rendering, input, timer, difficulty, notes, pad, and highlighting logic;
- domain logic requires DOM/browser globals to be unit-tested;
- adding a routine feature would still normally require editing `validate.sh` plus the same central logic file;
- validation depends primarily on fragile grep/string checks rather than behavioral/module tests;
- the restructuring introduces a framework/build system prohibited by the pitch;
- any existing gameplay, accessibility, offline, deployment, or smart-highlighting behavior regresses;
- runtime asset references or deployment artifact construction become more manual/fragile than before;
- `./validate.sh` is not green.

## 10. Empirical done criteria

Done means all of these are observable:

1. Structural tests or inspectable module boundaries prove core logic is DOM-independent.
2. Node-based module tests cover game state transitions, mistakes, notes/candidates, conflicts/highlighting inputs, difficulty/new-game state handling, and timer semantics where applicable.
3. Browser composition is visibly thin compared with the previous `app.js` god file.
4. `validate.sh` acts as a stable orchestrator and invokes module tests without embedding a growing sequence of feature-specific ad-hoc blocks.
5. Deployment/PWA references are coherent after the file layout change.
6. `./validate.sh` passes.
