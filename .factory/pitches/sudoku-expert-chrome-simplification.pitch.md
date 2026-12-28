# Pitch: expert-oriented chrome simplification — endgame overlay, on-demand configuration, quiet notes, offline guarantee, endgame sharing

## 1. Validated final objective

The Sudoku PWA completes its orientation toward recurrent expert players: the persistent chrome shrinks to only what is used during play, initial-game configuration exists only inside the new-game flow, end-of-game becomes a focused floating decision moment, and the notes control recedes to its correct supporting weight. The quiet design system and board-first minimalism of the merged Impeccable redesign are preserved and extended, not reopened.

User directives (verbatim intent):

1. Eliminate "How to play" entirely — the product is oriented to expert players.
2. Everything related to initial game configuration currently occupies space during the whole match while being used only at start; complete reorganization.
3. The end-of-game message (currently inline text below the board) should become a floating element with options to restart and to start a new game. User refinement: the floating overlay is for LOSS only; winning gets a subtler treatment.
4. Notes (take notes) should have less prominence.
5. New games default to Medium difficulty; the chosen difficulty is remembered in localStorage.

Additional user refinements:

6. During active play there is NO new-game control at all: the only way to start a new game is through end-of-game surfaces. Mid-game abandonment by button is deliberately sacrificed (memory-app philosophy: the product does not offer escape affordances mid-session).
7. A minimal passive difficulty text during play is acceptable (but never a control).
8. The game must be fully playable offline, guaranteed and validated.
9. End-of-game surfaces carry sharing affordances: share your result and share the app. Sharing never exists during active play.

## 2. Problem and evidence

Current live structure (verified against production HTML after the Impeccable merge):

- The controls row carries `New game` button + persistent `difficulty-label` + `How to play` disclosure during the entire match.
- The difficulty label is dead weight for 99% of session time: it is set once per puzzle and never changed mid-game.
- End-of-game communication is an inline `<p id="message">` plus a separate hidden `Restart this puzzle` button below the pad — split attention, no focused decision surface at the exact moment the user decides what to do next.
- The notes toggle renders as a first-class button inside the number pad row, competing with the digit keys that are the actual recurrent instrument.
- Difficulty currently defaults to Easy and is not persisted; expert users must re-select their level every single game — recurring friction for exactly the user type the product serves.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **How-to-play removed**: the disclosure element, its styles, and any now-dead rules markup are deleted entirely. No replacement help surface exists anywhere in the product.
2. **Configuration out of persistent chrome**: no difficulty control or difficulty picker chrome exists during play. Difficulty selection exists only inside end-of-game surfaces. A minimal passive difficulty text (non-interactive, visually quiet) is acceptable during play but never required. No new-game control exists during active play: the persistent chrome during play carries only in-game instruments (mistakes, timer) and optionally that passive difficulty text — nothing actionable.
3. **Loss floating decision surface**: when a game is LOST, a floating overlay/card presents the outcome with two actions: restart the same puzzle and start a new game. It replaces the inline endgame message plus hidden restart button pattern for the loss state. The overlay must be operable with keyboard and touch, must not trap the user, and the board may remain visible behind it. **Win stays subtle**: when a game is won, the outcome surface is quiet and non-floating (inline or similarly subdued treatment, builder freedom) — but it must still offer a path to start a new game, because no new-game control exists during play and the user must never be trapped in a finished puzzle. Difficulty selection for the next game is reachable from end-of-game surfaces (win or loss), since that is where new games begin. Non-terminal transient feedback during play may remain inline.
4. **Notes demoted**: the notes control is visually subdued and compact — clearly secondary to the digit keys — while remaining reachable and operable. Exact form is builder freedom within the quiet system (icon-weight control, reduced emphasis treatment, or relocation within the pad zone), but it must not change size/layout when toggled (stable geometry principle preserved) and must keep accessible state semantics.
5. **Medium default plus persistence**: a first-time user starts at Medium difficulty. The difficulty chosen for a new game is persisted in localStorage and preselected the next time the picker opens. Corrupted/unavailable storage degrades gracefully to the Medium default with no errors.
6. **Offline playability guaranteed**: after one online load, the complete game works with no network — reload, full gameplay, puzzle generation, notes, mistakes, timer, endgame surfaces. Every runtime asset must be covered by the service worker cache strategy; no gameplay or interface code path may depend on network availability.
7. **Endgame sharing**: end-of-game surfaces (both the loss overlay and the win surface) offer quiet share affordances for two distinct payloads: the player's result (difficulty, time, outcome — a compact copyable/shareable text) and the app itself (its URL). Web Share API where available with clipboard fallback; share failure or unavailable APIs degrade gracefully with no errors and no dead buttons. Sharing affordances exist only on end-of-game surfaces, never during active play.

## 4. High-level conceptual solution

Subtractive and structural iteration on the existing quiet system, not a redesign. The persistent chrome contracts to in-game instruments. Configuration becomes modal to the new-game flow. The end of a game becomes a single focused decision moment instead of scattered inline signals. The notes control keeps function but loses visual rank. This is a direct implementation task: no multi-pass design method is required or wanted; the design system is already established and this pitch extends it in its own direction.

## 5. Included scope

- Markup/style/script changes in the existing deployed files of `galiprandi/sudoku`.
- Removal of dead code/styles after the how-to-play and chrome reorganization.
- Endgame overlay implementation with keyboard/touch accessibility.
- localStorage persistence with graceful degradation.
- `DESIGN.md` update where the documented structure or design decisions change.
- `validate.sh` green; whatever validation exists must keep passing, extended where the repo's validation convention already covers the touched surface.

## 6. No-gos

- No redesign of the visual system: palette, typography, board, pad, and the quiet-system language stay as established.
- No gameplay-logic changes: generation, mistakes, notes behavior, undo of input, timing — untouched except where the chrome reorganization mechanically requires it.
- No reintroduction of help/rules/onboarding surfaces in any form.
- No multi-pass Impeccable method execution; this is a focused iteration.
- No actionable controls of any kind in play-time chrome beyond the instruments of play itself — no new-game button, no difficulty control, nothing that offers escape or reconfiguration mid-session. A passive non-interactive difficulty text is the only tolerated exception.
- No overlay usage for non-terminal states, and no overlay on win.
- No sharing UI of any kind during active play; no social-button chrome, no share icons in the play-time interface.
- No network dependency introduced anywhere: sharing must work offline too (clipboard fallback is inherently offline-capable; the app must never require connectivity to copy result text).
- No new dependencies, no build step.

## 7. Critical constraints

- Mobile one-screen fit and stable geometry principles from the redesign must be preserved: the chrome simplification must not regress the board-first compact layout.
- Contrast and accessibility floors already established (focus handling, aria semantics, keyboard operability) apply to the overlay and the demoted notes control.
- The endgame overlay must not appear before the game actually ends, must not appear on load, and must not reappear spuriously when a new game starts.
- Persistence must not break incognito/private modes or storage-disabled browsers.
- `validate.sh` mechanically requires specific ids, hooks and primitives at the base commit (verified by the gatekeeper at `bc83852`): in `index.html` the presence of `new-game-button`, `difficulty-label`, `difficulty-picker` with all four `data-difficulty` options, and `number-pad`; in `app.js` the named functions and a `confirm(` guard, with no `.style.` inline-style manipulation; in `service-worker.js` the network-first primitives. The implementation must therefore either (a) keep the required markup/hooks present but hidden or re-purposed into the endgame surfaces — driving all overlay/win/notes visibility through classes in `style.css`, never `.style.` — or (b) extend `validate.sh` in the same change to encode the new contract, keeping it green. Wholesale deletion that turns existing validation red without updating it is a rejection condition.

## 8. Builder freedoms

- Exact overlay structure, animation/transition choices within the quiet system, and dismissal semantics.
- Exact form of the demoted notes control.
- How the new-game flow surfaces difficulty selection (picker presentation details), provided difficulty configuration never occupies play-time chrome.
- Internal implementation organization.

## 9. Explicit rejection criteria

Reject if any of these occur:

- any help/rules content remains reachable in the product;
- any difficulty *control* (interactive affordance) is visible or reachable during an active game — a passive non-interactive difficulty text is explicitly permitted and is not a violation;
- the LOSS state is still communicated inline or requires scanning below the pad (the win surface may be inline/subdued per builder freedom — this criterion scopes to loss only);
- the notes control visually competes with digit keys or changes layout when toggled;
- any actionable control (new game, difficulty picker trigger) is reachable during active play before the game ends;
- winning leaves the user without a reachable path to start a new game;
- any share affordance appears during active play, or sharing produces errors/dead controls when the Web Share API is unavailable;
- gameplay, reload, or any interface surface fails without network after a first online load;
- losing does not produce the floating overlay with both restart-same-puzzle and new-game actions;
- a first-time user does not start at Medium, or a returning user's difficulty is not preselected;
- the overlay traps keyboard/touch users, blocks starting a new game, or appears spuriously;
- validate.sh is not green, or the mobile one-screen board-first layout regresses.

## 10. Empirical done criteria

1. Production-bound markup contains no how-to-play surface.
2. During an active game the visible chrome is only: in-game instruments (mistakes, timer) and optionally one passive non-interactive difficulty text. No actionable control of any kind is visible or reachable during active play.
3. Triggering a loss shows the floating overlay with both actions working; triggering a win shows a subtle outcome surface with a reachable new-game path.
4. First visit starts at Medium; choosing another difficulty persists across reload.
5. Offline evidence: after one online load, network-disabled reload and full gameplay through an end state works; the verification method is builder freedom but must be mechanically demonstrated in evidence.
6. Endgame surfaces expose working result-share and app-share with clipboard fallback.
7. `validate.sh` green.

## 11. Shaper recommendation: BET

Evidence verified: live production HTML structure after the Impeccable merge. Risk is low and subtractive; the design system is established; the user directives are explicit. Residual risk: exact overlay/demotion form is builder freedom — the rejection criteria and quiet-system constraint bound it. Condition that would change this recommendation: user retraction of any directive.
