# Feature: per-difficulty statistics

## Context

Progress-tracking motivates return play — every quality app tracks it. The game has difficulty levels, timer, win/lose outcomes, and localStorage persistence machinery.

## What to build

1. **Tracked per difficulty** (Easy/Medium/Hard/Expert separately): games started, games completed (won), games lost, best time, current win streak, total accumulated solve time of won games.
2. **Statistics view**: a simple, clean presentation accessible via a stats button — readable on mobile, consistent with the minimal visual language. Presentation freedom within that constraint.
3. **Storage**: localStorage, versioned schema, consistent with the persistence feature's corruption-tolerance rules (corrupt stats = silent reset, never crash).
4. **Semantics precision**: a game counts as started when the first player entry is made (not on load). Best time only counts won games. Abandoned games (new game started mid-play) count as neither won nor lost but DO count as started.
5. **Reset control**: a "reset statistics" action with confirmation — small and visually secondary.
6. **Zero-cost abstraction**: stats recording must never interfere with gameplay performance or complicate game logic — a thin recording layer.

## Acceptance criteria

- Play and win two Easy games at different times, lose one Hard: all numbers exact.
- Best time updates only when beating it.
- validate.sh extended with logic-level tests of the stats accumulation where feasible.
- Stats survive reload (they are persistent by nature).

## Explicitly out of scope

- No charts/graphs. No sharing. No achievements/medals/events. No per-puzzle history. No cloud.
