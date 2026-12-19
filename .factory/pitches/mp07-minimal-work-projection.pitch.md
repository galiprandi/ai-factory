# Full pitch: MP-07 — Minimal work projection

## 1. Validated final objective

Answer "where does each work item stand" without replaying the raw log: introduce the SDK's reusable consumption substrate and build the first projection — a disposable SQLite representation of per-work-item state, rebuildable from the events topic at any time, queryable through the CLI.

## 2. Problem and evidence

The validated architecture establishes Kafka as historical truth and projections as disposable, rebuildable derivatives of current state (`.factory/journal/20261217-154005Z-decision-state-truth-projections.md`). Today the log carries real factory history — two pitches, one complete work cycle — but answering "what is the state of each work item" requires manual tail reading and mental folding. Meanwhile every future actor needs consumption, and the SDK deliberately lacks it; MP-07 is where reusable consumption is born, scoped to read/replay primitives. Round decisions journalized (`20261219-090000Z`): state-per-work-item purpose, reusable consumption in MP-07, SQLite full rebuild, CLI query surface.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. SDK consumption substrate: a public read/replay API yielding messages from an approved topic in log order from the beginning, each decoded and annotated with contract validation status — malformed messages surface as annotated entries, never crash iteration. Manual partition assignment only: no consumer groups, no offset commits, no subscription management.
2. Work-item state derivation: per correlation chain in the events topic, the projection computes exactly one state from this closed set: `approved` (pitch approved, no implementation yet), `implemented` (latest implementation outcome `completed` awaiting audit), `audit-passed` (latest implementation audited pass), `audit-rejected` (latest implementation audited reject), `blocked` (latest implementation outcome `blocked`). Correction loops fold naturally: a new implementation caused by a rejecting audit supersedes prior state. Unknown/future event types in the log never break derivation — they are ignored for state but counted.
3. SQLite materialization: full rebuild from the log into a disposable SQLite database (stdlib `sqlite3`) — no incremental offsets, no consumer-group state; deletion and rebuild is always safe and produces identical state.
4. CLI query: a command that rebuilds the projection and prints per work item: correlation id, pitch title, current state, event count in chain, last event time and type — plus a summary of invalid/malformed messages surfaced. Machine-parseable output.
5. Validation-on-read integrity: projection derivation uses contract validation through the SDK; invalid messages in a topic are surfaced explicitly in the output, never silently dropped nor crashing the rebuild.
6. Evidence against the real log: projection of `ai-factory.events.v1` shows exactly the two real work items — the MP-05 pitch in state `approved`, the walkthrough chain in state `audit-passed` — with correct titles, counts, and times.
7. Evidence on controlled smoke data: projection of a mechanical fixture chain on smoke proves each state transition including blocked and correction-loop folding.
8. The projection never writes to any topic; reading never mutates broker state beyond fetches.
9. `README.md` documents the consumption substrate, projection semantics, state definitions, and CLI usage.

## 4. High-level conceptual solution

Three layers: SDK read/replay primitives over manual partition assignment; a pure fold function deriving per-correlation work-item state from validated event sequences; a disposable SQLite materialization rebuilt wholesale, queried through one CLI command.

## 5. Included scope

- SDK consumption substrate (read/replay only) with tests.
- Work-item state derivation logic with unit tests over synthetic chains.
- SQLite rebuild machinery and CLI query command.
- Real-log and smoke-controlled evidence.
- README documentation.

## 6. No-gos

- No consumer groups, offset commits, subscription management, or actor-oriented consumption APIs.
- No deadletter projection, no dashboards, no HTTP query service.
- No new event types, no writes to any topic by projection machinery.
- No incremental/stateful projection update machinery.
- No workflow enforcement or validation of process correctness — the projection reports, never judges.
- No new runtime dependencies.
- No mutation of existing events or prior audited implementation behavior.

## 7. Critical constraints

- Full rebuild from a fixed log must be deterministic: identical input produces identical projection content.
- Malformed/invalid messages never crash rebuild nor vanish silently.
- The projection is honestly disposable: evidence must prove delete-and-rebuild yields identical results.
- State derivation must handle the real chains and edge cases: implementation without audit, audit without newer implementation, correction loops, blocked outcomes, unknown types.
- Rebuild always reads the log; the SQLite file is a cache, not a source. Documentation must be precise about this.

## 8. Builder freedoms

- Substrate API shape, module layout, naming.
- SQLite schema design.
- CLI command/flag naming and output formatting details.
- Test organization and evidence mechanics within constraints.

## 9. Rabbit holes and risks

### Rabbit holes

- Generic projection framework, event-sourcing infrastructure, CQRS tooling.
- Incremental updating, checkpointing, consumer groups.
- Rich query language, filtering flags, watch mode.
- Process correctness validation (e.g. detecting audits without implementations).

### Residual risks

- Full rebuild cost grows with log size — fine at laboratory scale, will need incremental machinery eventually.
- State semantics are Shape-Up-flavored; other workflow flavors would need derivation evolution — accepted, versioning policy applies.
- The projection trusts causal-chain honesty; nothing prevents fabricated or out-of-order manual facts — accepted v1 posture.

## 10. Empirical done and acceptable evidence

1. Offline substrate tests: iteration order, validation annotation, malformed-message resilience, no network needed for unit-level logic.
2. Real-log evidence: projection of events topic shows exactly two work items with correct states/titles/counts — MP-05 `approved`, walkthrough `audit-passed`.
3. Smoke-controlled evidence: mechanical chains prove every state including blocked and correction-loop supersession.
4. Malformed-message evidence: a topic containing non-JSON/raw messages (smoke) rebuilds without crashing and surfaces them explicitly.
5. Disposability evidence: delete SQLite, rebuild, content-identical results.
6. Determinism evidence: two consecutive rebuilds identical.
7. Broker-state evidence: watermarks unchanged, zero writes attributable to projection operations.
8. Offline suite green; no-network evidence passes.

## 11. Rejection criteria

- Consumer groups, commits, or subscription APIs appear.
- Any projection write to a topic.
- Malformed input crashes or silently drops.
- Non-deterministic rebuild or non-disposable state semantics.
- States outside the closed set or invented workflow judgment.
- New dependencies or mutation of prior audited implementation.

## 12. Shaper recommendation

**BET** — approved by the user 2026-12-19.
