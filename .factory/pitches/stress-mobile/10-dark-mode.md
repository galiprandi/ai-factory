# Feature: dark mode

## Context

Mobile players play in bed, on the couch at night, in dark rooms. Dark mode is table stakes for any serious mobile app. The game currently has a light-only minimal theme using hardcoded colors.

## What to build

1. **Theme system refactor**: extract the color palette into CSS custom properties (variables) so themes swap cleanly.
2. **Dark theme**: a carefully tuned dark palette — board lines readable but soft, digits clear, highlight states (selection, peers, same-number, conflicts) all distinguishable in dark. Conflict/warning colors must remain unambiguous in dark.
3. **Toggle control**: a small persistent toggle (sun/moon or similar) accessible during play. Touch-friendly but visually secondary.
4. **System preference**: first visit respects prefers-color-scheme. Once the user manually toggles, their explicit choice wins forever after (persisted in localStorage).
5. **No flash**: on load, apply the correct theme before first paint as much as feasible — no light-flash-then-dark for dark users.
6. **meta theme-color**: update the theme-color meta tag dynamically to match the active theme (mobile browser chrome tinting).

## Acceptance criteria

- Every screen state inspected coherent in both themes: givens, entries, notes, mistakes, buttons, pad, messages, all highlight types.
- Preference persistence and system-default logic exact.
- validate.sh extended: mechanical checks for CSS variable usage (no new hardcoded color hexes in component styles — the variables discipline).
- PWA manifest colors reviewed for consistency.

## Explicitly out of scope

- No additional themes beyond light/dark. No theme scheduling. No animations beyond trivial transitions. Do not redesign anything visual beyond the palette — this is a recolor, not a redesign.
