---
type: correction
created_at: 2027-01-02T10:50:00Z
author: builder
tags: [monitoring, cli, correction, merge-integration]
related: [2027-01-02-monitoring-experience-build, 2027-01-02-monitoring-correction-cycle-1]
supersedes: null
---

# Monitoring experience — correction cycle 2 (base-branch integration)

## Context

The audited delivery branch (2bc9052) fell behind `main` after PR #32 merged
the terminal-state-folding baseline (a83fc0b). GitHub reported mergeable=false
on PR #34. This correction cycle integrates `origin/main` into the delivery
branch; it is NOT an audit rejection — the delivered monitoring work passed
its semantic audit.

## The overlap

Both branches rewrote `factory status`: the baseline (terminal folding +
concise live board, `--include-terminal`/`--full`, noise collapsing) and the
pitch (exception-first attention envelope, `--board`, lane-aware stalls,
actor health, lifecycle phases). Genuine overlaps:

- terminal folding — convergent design, same terminal facts (merge completed,
  cancellation applied, not-buildable verdict): the pitch's richer monitoring
  projection (`monitoring.derive_terminal`) is the single fold, and terminal
  kinds are mapped to the baseline state vocabulary
  (completed/cancelled/rejected) wherever baseline consumers read them.
- noise collapsing — convergent: the pitch's mechanical work-anchor rule is
  strictly stronger than the baseline's type-prefix noise test; noise groups
  never appear as work chains, satisfying both contracts.
- concise board — preserved: `status["chains"]` is a correlation-keyed map of
  slim rows (correlation id, state, title, phase, last time); `--full`
  upgrades rows to complete detail; `--board` populates the pitch's
  `live_work.chains` rows; `--include-terminal` exposes folded history under
  `terminal_chains` (work chains with mapped states plus honestly-labelled
  noise groups).
- exception-first envelope — preserved in full: attention_required,
  exceptions, actor_health summary, live_work counts.

## Envelope trimming for the binding 25-line healthy budget

The union envelope exceeded the pitch's binding "~25 lines of JSON when
healthy" by three lines. Resolution: `pending_interventions` and
`recent_merges` are present only when non-empty (conditional presence — the
empty list is noise in an exception-first design, and both remain fully
discoverable through `chains list` / `interventions list`), and the
`visibility_note` key was dropped from the envelope (the guidance lives in
`factory discover` synopses and docs/operations.md, which is where an agent
learns the tool). All pitch-critical keys and all baseline keys survive.

## Phase-vocabulary reconciliation

Two pre-existing baseline assertions expected the coarse per-fact phase labels
(`pitch-approved`, `implementation`) which the audited pitch replaced with its
binding lifecycle vocabulary (`build`, `audit`, ...) — the pitch's acceptance
criteria mechanically test exactly those names. The assertions were updated to
the lifecycle names with the semantic mapping documented inline: `build` is
the same stage the old fold labelled `pitch-approved`; `audit` is the same
stage it labelled `implementation` (implementation completed, awaiting
audit). The test intent — correct phase derivation — is unchanged; no
behavior was altered.

## Evidence

- `git merge origin/main` conflicts in: ai_factory_ops/commands.py,
  ai_factory_ops/ops.py, scripts/factory, docs/operations.md — all resolved
  preserving both intents; resolution committed as 61f48b3.
- Offline suite post-integration: 936 tests run, 0 failures — PASS. All
  baseline terminal-folding and noise-collapsing tests pass against the
  integrated implementation; all pitch monitoring tests pass (phases,
  exceptions, lane-aware stalls, actor health, telemetry-never-chains);
  the healthy-factory 25-line budget passes; the LLM round-trip attention
  question test passes.
