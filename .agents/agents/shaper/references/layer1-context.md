# Layer 1 context contract

This factory uses an adapted context-organizer model. Layer 1 documents are living context, not static paperwork.

## Layer 1 files

- `README.md` — purpose, stack, environment, prerequisites, bootstrap commands.
- `AGENTS.md` — inventory of agents/skills/tools, operational constraints, routing rules, security policies.
- `DESIGN.md` — visual tokens, UI component catalog, state patterns, accessibility criteria.
- `BEHAVIOR.md` — verified business behavior generated from tests or equivalent evidence; never manually authored as the primary source.
- `ADR.md` — architectural or high-impact decisions with context, decision, and consequences. Append-only.

## Adapted ownership by cause

### Shaper

Maintains `AGENTS.md` and `ADR.md` when shaping changes:

- roles or responsibilities;
- operational rules;
- routing rules;
- durable product/system decisions;
- high-impact constraints.

### Builder

Maintains `README.md` and `DESIGN.md` when implementation changes:

- runtime, framework, dependencies, setup, or execution commands;
- UI components, tokens, visual patterns, or accessibility behavior.

### Auditor

Verifies that `BEHAVIOR.md` is fresh, evidence-generated, and consistent with the approved pitch. The auditor does not manually invent behavior documentation.

## Shaper reading obligations

Before shaping, read relevant Layer 1 files when they exist:

- `README.md` for project purpose, environment, and bootstrap constraints;
- `AGENTS.md` for operational constraints and available agents/skills;
- `DESIGN.md` before UI or visual shaping;
- `ADR.md` before structural, architectural, or high-impact decisions;
- `BEHAVIOR.md` before touching verified business behavior.

## Language rule

All Layer 1 documentation and all documentation under `.agents/` must be written in English.
