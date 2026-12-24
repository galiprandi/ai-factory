# AUDIT — MP-24 operational observability surface

**Verdict: PASS**

Independent auditor. Every claim in `.factory/journal/20261224-170300Z-claim-mp24-operational-observability.md` was verified empirically against the approved pitch `.factory/pitches/mp24-operational-observability.pitch.md` (rejection criteria, section 10). Nothing was taken on trust.

## 1. Verbatim pass-through — VERIFIED with independent re-computation

- `ai_factory_runtime/acp_metadata.py` inspected line by line: `RawAcpSessionMetadataCapture` deep-copies whole wire objects (`copy.deepcopy` of complete `result` objects and complete `session/update` params). No validation, no normalization, no renaming, no field selection anywhere inside included objects. `metadata()` returns `None` when nothing was captured — absent stays absent, no fabrication, no fallback.
- Emission paths (`ai_factory_runtime/dispatcher.py` lines ~1051, ~1685, ~2095) are pure conditional spreads: `{"acp_session_metadata": result.acp_session_metadata}` included only when the object is a dict. Zero transformation between capture and event payload. Checkpoint restore paths (lines 764, 846) pass it through unchanged.
- **Independent re-run of the boundary evidence**: I re-executed `scripts/events/mp24_metadata_boundary_evidence.py` myself over the same 12 real captured sessions (input files exist operator-locally; all 12 input SHA-256s match the committed artifact exactly). Result: my rerun produces rows **identical** to the committed `.factory/evidence/mp24/metadata-boundary-evidence.json` — all 12 rows `all_wire_results_exact: true`, `metadata_updates_exact_verbatim: true`, zero content streams in metadata. Not cherry-picked: the rows cover devin builder/auditor/merger, agy, opencode, pi-acp sessions with hundreds of content-stream updates excluded (e.g. 366 excluded in one pi-acp session).
- **Independent spot check with my own correlation logic** (not the builder's script) on the pi-acp session `27870776-...`: wire update types were `agent_message_chunk: 82, agent_thought_chunk: 236, tool_call: 9, tool_call_update: 39` (all excluded) vs `usage_update: 17, available_commands_update: 1, session_info_update: 4` = exactly the 22 captured metadata updates. My own JSON-RPC id correlation confirmed `initialize`, `session/new`, `session/prompt` result objects byte-equal to the capture. No captured metadata update carries any content-ish key.
- End-to-end emission verbatimness is test-proven through real dispatcher machinery (`tests/test_dispatcher_git.py::test_raw_acp_metadata_is_inlined_verbatim_when_present`): emitted v2 event payload deep-equals the runtime object including dialect-specific raw keys; absent metadata produces no key at all (line 213 test).
- Methodology note (not a defect): the update-params comparison in the evidence script selects wire metadata objects using the same classifier as the capture, so it proves copy fidelity, not classification correctness. Classification correctness is inherently a judgment boundary (see finding 11); response-object equality is fully independent and sound.

## 2. Contract evolution — VERIFIED additive-only

- `diff` of v1 vs v2 payload schemas (all three: implementation/audit/merge completed): the only change is the added **optional** `acp_session_metadata` object plus description text. Required fields unchanged, `additionalProperties` unchanged.
- Consumers accept both versions: `IMPLEMENTATION_COMPLETED_TYPES` frozensets in `dispatcher.py` (lines 81–93), `audit.py` (40–42), `merger.py` (36–38) match v1 and v2; line 293–294 expands expected types transitively. v1 fixtures still validate in the green suite.

## 3. Emergent topology — VERIFIED

- No hardcoded actor/role/pipeline structure in `ai_factory_events/operational.py` or the CLI. `role_for_actor` derives labels only from the actor URN/event type evidence; `_terminal` matches `.completed.` type patterns, not actor names.
- `test_update_idempotent_rebuild_equivalent_and_novel_topology_emerges` genuinely proves a `builder.novel-role` actor appearing with zero configuration, plus rebuild equivalence and idempotency in the same test.
- **Live empirical confirmation**: I ran the CLI against the real broker myself — topology showed `auditor.devin`, `builder.agy`, `builder.devin`, `builder.opencode`, `builder.pi_acp`, `dispatcher` etc. purely from bus evidence.

## 4. CLI thin-client discipline — VERIFIED

- `scripts/events/operational_cli.py` (94 lines) contains only argparse, one `_compact` rendering helper (strips event payloads from the default high-level surface), and SDK calls. All query semantics (`in_flight`, `query_range`, `get_chain`, `update_projection`) live in the SDK. `tests/test_operational_cli.py` proves delegation with mocks. Minor wart (not a violation): `--database` is a global argparse argument and must precede the subcommand.

## 5. Projection truthfulness — VERIFIED

- `_insert_or_verify` compares topic/partition/offset/envelope byte-for-byte on overlap and raises `ProjectionDivergenceError` on any mismatch — fail-closed, test-proven (`test_overlap_mismatch_fails_closed_as_divergence`).
- Beyond-retention marking genuinely works: `test_beyond_retention_facts_are_honestly_marked` simulates retention aging, asserts aged facts keep `retained_in_broker: False` with explicit `history_note` while fresh facts are re-verified. I read the test; it tests exactly what the claim says.
- Schema evolution drops derived state rather than migrating — disposable by design, as documented.

## 6. No critical-path coupling — VERIFIED

- Zero imports of the projection anywhere in `ai_factory_runtime/`. The projection is a passive consumer; chain execution never touches it.

## 7. Regression — VERIFIED by independent execution

- **I ran `./validate.sh` myself: 496 tests, OK, no-network offline evidence PASS** — matches the claim exactly.
- **MP-23 byte-identical reproducibility independently re-verified**: I re-ran `scripts/distill_behavior.py` into a fresh directory — all four outputs (`behavioral-chains.json`, `behavioral-facts.jsonl`, `behavioral-surface.md`, `distillation-manifest.json`) byte-identical to committed artifacts.
- MP-20 economics: committed artifact hashes (`aca2adb1…` raw, `6fd01ae8…` summary, `b4ebefd0…` derived tables) match the claim's committed-side values exactly. The reproduction side was ephemeral (`/tmp`, unverifiable); I did not re-run the full multi-root economics pipeline, but determinism of the same script family is corroborated by the MP-23 independent re-verification.

## 8. No-gos sweep — CLEAN

- No alerting/anomaly/escalation logic added (the `escalated` chain state is a read-only label for pre-existing `human_intervention` bus facts — observability, not escalation machinery).
- No reasoning streams/tool payloads in events or committed artifacts: all four mp24 evidence artifacts contain only hashes, counts, identities, verdicts (verified: no long string content in any artifact).
- No estimated/fallback metadata anywhere (`grep` clean; absent-stays-absent test-proven).
- No UI/web server. No bus mutation — consumption only, confirmed by live run.

## 9. Public repo hygiene — VERIFIED

- `.factory/projections/` gitignored; the mp1617 job-record inputs to boundary evidence are untracked operator-local files (confirmed `git ls-files` empty). Credential scan artifact consistent with my own inspection of the committed artifacts.

## 10. README honesty — VERIFIED

- The in-flight visibility bound is documented prominently and honestly ("terminal-completion-only", no progress signal, bounded by what actors emit). Usage instructions work: I executed both `live` and `range` modes against the real broker — `live` rendered in-flight chains with emergent topology; `range` over 2026-12-20..24 returned 26 chains / 111 events with correct drill-down compaction behavior.

## 11. Builder's ambiguity decisions — ADJUDICATED as defensible

- **tool_call/plan whole-object content classification**: defensible against the pitch's letter. The pitch simultaneously forbids field selection of metadata and forbids tool payloads in events; `tool_call`/`tool_call_update` objects intrinsically carry payload content. Since field selection is forbidden, whole-object classification is the only available boundary, and content-side classification is the hygiene-conservative choice. The cost (loss of tool-call id/kind/status protocol metadata) is real but forced by the pitch's own constraints — principled, not convenient.
- **notice/session_message classified content despite never observed**: conservative-by-name, same principle. Forward-unknown types defaulting to metadata is the pitch-required protocol-evolution behavior.
- One forward-looking risk worth shaper awareness (not a violation, it is the pitch's own design): a *future* ACP content-carrying update type would default-forward into events as "metadata". Zero-factory-change evolution and content hygiene are in tension for unknown types; ADR-001 chose evolution. Documented openly in README and module docstring.

## Minor observations (non-blocking, no rework required)

1. `metadata-boundary-evidence.json` header field `harness_dialect_count: 6` actually counts distinct actor identities (devin appears as builder/auditor/merger); distinct harness dialects are 4 as correctly stated in the claim text and README. Cosmetic mislabel, not inflated coverage — the 12 rows and 4-dialect coverage are real.
2. CLI `--database` must precede the subcommand (argparse global-arg ordering); README examples don't use `--database` so instructions as written are correct.
3. MP-20 full-pipeline reproduction not independently re-executed by this audit (ephemeral repro dir); committed-side hashes verified, determinism corroborated via MP-23.

## Rejection-criteria sweep (pitch section 10)

| Criterion | Result |
|---|---|
| Emitted metadata differs from protocol return | Not triggered — capture byte-exact over 12 real sessions, independently re-verified; emission path pure pass-through, test-proven end-to-end |
| Normalization/field selection in emission path | None found |
| Hardcoded topology | None found |
| Estimated rather than native metadata | None — absent stays absent |
| Raw streams in events/artifacts | None found |
| Silent projection divergence possible | No — byte-for-byte overlap verification, fail-closed, test-proven |
| CLI query logic outside SDK | None found |
| Enrichment breaks consumers | No — additive v2, dual-type matching, 496 tests green |
| Chain execution depends on projection | No — zero coupling |
| In-flight visibility overstated | No — honestly bounded and documented |

**Verdict: PASS.** No findings require builder correction. The forward-looking unknown-type content-leak tension (finding 11) is noted for shaper awareness but is the pitch's ratified design, not a deviation.
