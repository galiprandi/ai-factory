# Experiment Journal

This directory is the durable memory of the AI factory laboratory.

It exists to preserve conceptual decisions, hypotheses, evidence, corrections and learnings while the factory is iterated. During the experimental phase, this journal replaces the premature creation of immutable ADRs.

## Core rules

1. **Append-only:** never edit an existing journal entry after creating it.
2. **Corrections are new entries:** if a decision or interpretation changes, create a new `correction` or `decision` entry that references the earlier file.
3. **File per entry:** every entry is a separate Markdown file.
4. **English only:** all journal content must be written in English.
5. **Shaper-only authorship in v0:** only the Shaper writes entries during this phase. User input is captured and distilled by the Shaper.
6. **Capture after each validation:** after each validation round that confirms, corrects or opens meaningful knowledge, the Shaper must write an entry.
7. **No secrets:** never store credentials, tokens, private keys or sensitive personal data.
8. **No index in v0:** navigation relies on filenames, timestamps and search.
9. **No enforcement in v0:** append-only behavior is a documented convention, not technical enforcement.
10. **Not an event log:** this journal stores human/strategic knowledge. Kafka will store operational factory events.

## Naming convention

Files must use this format:

```text
YYYYMMDD-HHMMSSZ-<type>-<slug>.md
```

Example:

```text
20261217-120000Z-decision-event-backbone-mandatory.md
```

Use UTC time in the filename and in `created_at`.

## Valid entry types

- `decision` — a validated working decision for the current experiment. It is not an ADR and may later be corrected.
- `hypothesis` — an unproven idea or expected behavior that must be tested.
- `open_question` — an unresolved question that must not be treated as decided.
- `evidence` — observed facts, outputs, repository state or experiment results.
- `experiment` — definition or result of a laboratory experiment.
- `correction` — a correction of previous understanding, naming, scope or interpretation.
- `learning` — distilled knowledge learned from success, failure or iteration.

## Required frontmatter

Every entry must start with:

```yaml
---
type: <valid entry type>
created_at: <UTC ISO 8601 timestamp>
author: shaper
tags: []
related: []
supersedes: null
---
```

`related` may reference earlier journal filenames. `supersedes` must reference the file being corrected or replaced when applicable.

## Distillation rule

Do not create ADRs during the experimental phase. When the experiment stabilizes, run a final distillation round and create only the ADRs that remain necessary.
