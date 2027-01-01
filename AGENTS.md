# AGENTS.md

## Purpose

This file is the operational routing layer for agents working in this repository. The detailed experimental memory is the append-only journal under `.factory/journal/`; this file summarizes only durable operating rules.

## Canonical context

- Product and system decisions: `.factory/journal/`
- Shaper role definition: `.agents/agents/shaper/SHAPER.md`
- Layer 1 adaptation: `.agents/agents/shaper/references/layer1-context.md`
- Post-pitch custody rules: `.agents/agents/shaper/references/post-pitch-custody.md`
- User-facing usage and validation commands: `README.md`

## Documentation map

The repository documentation is split between present-tense operating truth and historical record:

- `README.md` — present-tense entry point: purpose, current architecture summary, quick validation.
- `docs/architecture.md` — present-tense system architecture (bus, contracts, control plane, execution plane, trust boundary).
- `docs/operations.md` — present-tense operator commands and recovery procedures.
- `docs/milestones.md` — **historical** per-milestone record; reference material, not current operating truth.
- `ADR.md` — durable cross-cutting architectural decisions; append-only.
- `.factory/journal/` — append-only experiment journal: the continuous memory of the project.

Present-tense documents (`README.md`, `docs/architecture.md`, `docs/operations.md`) must describe the system as it currently is; history belongs in `docs/milestones.md` and the journal. `./validate.sh` enforces present-tense doc integrity mechanically (the documentation checks in `tests/test_documentation.py`); do not treat doc freshness as a review-time-only concern.

All repository documentation must be written in English. Communication with the user may be in Spanish.

## Roles

### Shaper

The Shaper shapes every product or system change before implementation. The Shaper recommends but never approves bets; only explicit user approval converts a pitch into work. The Shaper does not implement implementation artifacts and does not independently certify audit outcomes.

### Builder

A Builder implements exactly one approved pitch. A Builder must stop and report ambiguity rather than improvising scope. Builder completion reports are implementation claims, not acceptance evidence.

### Auditor

An Auditor independently validates implementation against the approved pitch, scope, no-gos, rejection criteria, and empirical done criteria. Semantic audit is separate from deterministic quality validation.

## Required workflow

1. Shape the change and resolve critical ambiguity.
2. Obtain explicit user approval for the pitch.
3. Delegate implementation to a Builder.
4. Record the Builder outcome as a claim, not acceptance.
5. Delegate independent audit to an Auditor.
6. Preserve journal evidence and implementation only after the required validation outcome.

Clear violations inside an approved pitch return to the Builder for correction and re-audit. Ambiguity returns to the Shaper. Wrong or incomplete pitches require reshape and renewed explicit user approval.

## Git policy

- Local commits are used to preserve validated context and audited implementation.
- Never push, open a pull request, or merge without explicit user confirmation.
- Do not rewrite history or perform destructive Git operations.

## Infrastructure safety

- The existing Redpanda broker is shared local development infrastructure.
- Do not restart, reconfigure, upgrade, stop, or otherwise mutate the Coolify-managed Redpanda service unless a future approved pitch explicitly requires it.
- Do not consume, modify, delete, or write unrelated project topics.
- Do not store secrets in this repository.

## Improvement backlog

- Curated friction and improvement backlog: `.factory/improvement-backlog.md`.
- Record frictions and errors there with evidence links, then attack them one at a time in explicit improvement sessions. Do not batch unrelated fixes merely because they were discovered together.

## Layer 1 status

- `README.md` exists and is maintained when runtime or usage commands change.
- `AGENTS.md` is this file.
- `DESIGN.md` is intentionally absent because the repository currently has no UI or visual design surface.
- `BEHAVIOR.md` is intentionally absent because no evidence-generated behavior pipeline exists yet; it must not be manually invented.
- `ADR.md` exists since MP-24 shaping: it records only durable cross-cutting architectural principles (currently ADR-001 pass-through metadata). The experiment journal remains the continuous memory; ADRs are reserved for principles that outlive individual milestones.
