# MP-23 behavioral facts schema — decision-question traceability

The schema is designed backwards from decision questions, not forwards from data availability
(pitch constraint, rejection criterion). The machine-enforced copy of this mapping lives in
`ai_factory_runtime/behavior.py::DECISION_QUESTIONS` and is embedded in every distilled fact;
this document is the readable version.

## Decision questions → fields

| ID | Decision question | Consumer | Fields it drives |
|---|---|---|---|
| DQ1 | Did the actor loop, stall, or repeat itself instead of progressing? | anomaly detection of looping/stuck agents | `iteration.tool_call_count`, `iteration.repeated_tool_signature_max_run`, `iteration.distinct_tool_signatures`, `errors.failed_tool_call_count`, `duration_seconds`, `thinking.acting_ratio` |
| DQ2 | Did the builder struggle, go off-scope, or use unexpected tools? | arbiter risk judgment informed by builder process | `tool_inventory.by_kind`, `tool_inventory.exec_verbs`, `tool_inventory.edit_targets`, `errors.error_rate`, `permissions.denied_count` |
| DQ3 | Did the auditor behaviorally verify (read the diff, run validation) or rubber-stamp? | audit rigor assessment | `verification.diff_read_observed`, `verification.validation_exec_observed`, `verification.read_target_count` (via `tool_inventory.read_target_count`), `tool_inventory.by_kind`, `duration_seconds` |
| DQ4 | How is consumption distributed across thinking vs acting within a job? | economics refinement beyond token totals | `usage.per_usage_update`, `thinking.thought_chunk_chars`, `thinking.message_chunk_chars` |
| DQ5 | Which behavioral dimensions are observable per harness dialect? | coverage honesty / harness agnosticism evidence | `coverage.*`, `vendor_enrichment.*` |

## Schema layers

1. **Harness-agnostic core** — all top-level fields except `vendor_enrichment`: counts, ratios,
   booleans, bounded target metadata. Computable from any ACP-conformant stream.
2. **Vendor enrichment (isolated)** — `vendor_enrichment` carries dialect-specific observations
   (e.g. devin's `cognition.ai/*` meta namespaces, inference tool names). Core semantics never
   depend on it.
3. **Coverage honesty** — `coverage` records which dimensions the harness actually populated.
   MP-23 demonstrated consequence: pi-acp/opencode emit no `rawInput` on tool calls
   (`tool_target_detail_observed: false`), so target-dependent signals (DQ1 repetition, DQ2
   inventory detail) are invalid cross-harness comparisons — disclosed, not smoothed over.

## Evidence safety

- No raw reasoning, message text, prompts, or full tool inputs are copied. Measurements only:
  counts, character lengths, booleans, first-token exec verbs, bounded path excerpts, sha256
  linkage hashes of raw inputs for reproducibility.
- Bounded excerpts pass through secret-shape redaction patterns; the committed corpus was
  additionally scanned (longest string in facts: 117 chars, a source path).

## Reproducibility linkage

Each fact carries `source_sha256` (hash of the operator-local raw job record) and `source_path`.
The raw streams themselves remain operator-local per custody rules; anyone with custody can
reproduce byte-identical facts with `python3 scripts/distill_behavior.py` (no timestamps are
embedded; determinism verified by double-run byte comparison).
