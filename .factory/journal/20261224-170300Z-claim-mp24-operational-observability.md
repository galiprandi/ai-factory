# Implementation CLAIM — MP-24 operational observability surface

This is an implementation claim, not acceptance evidence. An independent auditor must verify every statement empirically against the approved pitch `.factory/pitches/mp24-operational-observability.pitch.md`.

## Per pitch-section accounting

### 1. Enriched completion facts — raw pass-through (claimed implemented)

- `ai_factory_runtime/acp_metadata.py` implements the wire-level capture boundary. Response objects for `initialize`, `session/new`, `session/prompt` and every non-content `session/update` params object are deep-copied whole, verbatim. No validation, no normalization, no renaming, no field selection inside any included object. Absent metadata stays absent (`metadata()` returns `None`; emission sites include the field only when a dict exists — `dispatcher.py` lines ~1051, ~1685, ~2095).
- The metadata/content boundary decision (documented in the module docstring and README): exclusion is whole-object by wire-level update type, never field selection. Content-stream types (message/thought chunks, tool_call/tool_call_update, plan variants, compaction summaries, prompt suggestions, session messages, notices) are excluded whole because they carry transcript/reasoning/tool-payload content. Everything else — including unknown future update types — passes verbatim. Unknown-type default-forward is deliberate: protocol evolution requires no factory change.
- Contract evolution is additive: `implementation.completed.v2`, `audit.completed.v2`, `merge.completed.v2` schemas registered alongside v1 (`contracts/events/registry/event-types.v1.json`); `acp_session_metadata` is optional, not required. v1 fixtures and v2 fixtures both validate.
- **Dialect observation**: real captured sessions differ substantially per harness — pi-acp sessions emit hundreds of thought chunks; opencode emits many tool_call_updates; metadata-class updates observed across dialects include `usage_update`, `available_commands_update`, `session_info_update`, `config_option_update`, `current_mode_update`. All are passed verbatim.

### 2. Persistent projection (claimed implemented)

- `ai_factory_events/operational.py`: SQLite-backed (`.factory/projections/operational.sqlite`, gitignored), WAL mode. `update_projection` replays the retained bus finitely on every invocation, inserts new facts keyed by immutable event id, and verifies overlapping facts byte-for-byte (topic/partition/offset/envelope). Mismatch raises `ProjectionDivergenceError` — fail-closed, no silent divergence. `rebuild_projection` drops and rebuilds within retention.
- **Gap found and fixed during this build**: the original WIP docstring claimed beyond-retention facts were "honestly marked" but no marking existed. Implemented: `retained` column, reset/marking per replay, exposed per-fact as `_projection.retained_in_broker` plus an explicit `history_note` on aged facts. Schema marker `mp24-operational-v2`; schema evolution drops derived state rather than migrating (disposable by design).
- Chain execution does not depend on the projection — it is a passive consumer, no coupling into any actor path.

### 3. Emergent topology (claimed implemented)

- No hardcoded actor/role topology anywhere in projection, SDK, or CLI. `tests/test_operational.py::test_update_idempotent_rebuild_equivalent_and_novel_topology_emerges` proves a `builder.novel-role` actor — never configured anywhere — appears in topology/role queries solely because its events exist on the bus. Rebuild equivalence and idempotency are asserted in the same test.

### 4. Python SDK (claimed implemented)

- `update_projection`, `rebuild_projection`, `in_flight`, `query_range`, `get_chain`, `topology`, `status` in `ai_factory_events/operational.py`. Drill-down exposes full event payloads including verbatim `acp_session_metadata`.

### 5. CLI exactly two modes (claimed implemented)

- `scripts/events/operational_cli.py`: exactly `live` and `range`. Both modes call `update_projection` then render SDK results; no query logic in the CLI. `tests/test_operational_cli.py` proves thin-client discipline (CLI delegates, compacts event payloads by default, drill-down via `--chain`).

### 6. Regression (claimed green)

- `./validate.sh`: **496 tests OK**, no-network offline evidence PASS (run at claim time).
- MP-20 economics reproducibility: re-ran the full pipeline into `/tmp/mp24-econ-repro` — usage raw/summary byte-identical, economics derived tables byte-identical, analysis identical except `generated_at`. Artifact: `.factory/evidence/mp24/mp20-economics-reproducibility.json`.
- MP-23 byte-identical distillation: re-ran `scripts/distill_behavior.py` into `/tmp/mp24-mp23-repro` — all four outputs byte-identical. Artifact: `.factory/evidence/mp24/mp23-distillation-reproducibility.json`.

## Evidence locations

- `.factory/evidence/mp24/metadata-boundary-evidence.json` — 12 real captured ACP sessions, 4 harness dialects (devin builder/auditor/merger, agy, opencode, pi-acp). Every captured response object byte-exact-equal to the wire object; every captured metadata-update params list element-wise equal to the wire sequence; zero content-stream objects in captured metadata. Input job-file SHA-256s included so the auditor re-running over the same operator-local captures can confirm identical inputs. The artifact contains only hashes, counts, identities, verdicts — no content.
- `.factory/evidence/mp24/mp20-economics-reproducibility.json`, `mp23-distillation-reproducibility.json`, `credential-scan.json`.
- Tests: `tests/test_acp_metadata.py`, `tests/test_operational.py` (4 tests incl. beyond-retention marking and divergence fail-closed), `tests/test_operational_cli.py`.

## Honest limitations and deviations

- **In-flight visibility bound (documented finding)**: mid-job, the bus knows only dispatch/trigger facts and elapsed time. A running actor emits no intermediate bus facts — no percent, no current tool, no live progress. `live` shows which chains lack terminal facts, actors/roles, first/last fact times, causal lineage — nothing more. Job visibility is `terminal-completion-only` and the SDK says so. This is inherent to what actors emit, not a projection defect; changing it is outside the pitch.
- **No live end-to-end enriched chain yet**: no real chain has run since enrichment was implemented, so no real bus-carried v2 completion fact exists yet. Verbatimness is evidenced at the capture layer over real recorded sessions (strong evidence, but replayed, not live-emitted). The first real chain after deployment will be the live confirmation.
- **Boundary evidence inputs are operator-local**: input job logs contain content streams and therefore cannot be committed to the public repo; the committed artifact carries input SHA-256 linkage. An auditor with access to the operator machine can re-run `scripts/events/mp24_metadata_boundary_evidence.py` over the same captures.
- Broker retention of the shared deployment limits rebuild depth; beyond-retention accumulated history is marked, not hidden.
- **Dialect coverage**: boundary evidence covers 4 dialects but only metadata-class update types observed in those real sessions. Harnesses may emit other metadata types in the future — by design they pass verbatim without factory change; this is claimed by construction (unknown-type default-forward), evidenced only for the `session_update_type` discriminator logic in unit tests.
- The `session_update_type` discriminator accepts both `sessionUpdate` and `session_update` keys for classification only; this is wire-dialect tolerance for the content/metadata decision, never a rewrite of transported data.

## Ambiguity decisions made (reported, not hidden)

1. **Whole-object exclusion vs. field selection**: the pitch forbids field selection of metadata but also forbids tool payloads in events. `tool_call`/`tool_call_update` objects carry both protocol metadata (ids, kinds, status) and payloads. I classified them whole as content-stream because their payload content dominates and the pitch names tool payloads explicitly as excluded. Same for plan updates. This is a judgment call on the metadata/content line — documented in README and module docstring.
2. **`notice`/`session_message` types**: not present in any observed real dialect session, but classified as content by name (they carry message text). Forward-unknown types default to metadata.

## Credential scan

`.factory/evidence/mp24/credential-scan.json` — zero real credential hits; only pre-existing intentional fake redaction-test fixtures in test files.

## Commits

- `131fcf5` — boundary evidence over 4 dialects
- `51519fd` — beyond-retention marking, retention test, README docs, reproducibility artifacts
- (final claim commit follows)
