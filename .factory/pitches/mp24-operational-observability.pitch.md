# Pitch: MP-24 — operational observability surface: the factory visible in flight

## 1. Validated final objective

The factory's operation becomes observable at high level: a persistent projection consumes the event bus and exposes — through a Python SDK and a CLI built on it — what is in flight right now and what happened in any date range, with drill-down into completed work. Simultaneously, actor completion facts are born carrying the ACP protocol's session metadata verbatim inline — raw pass-through, unvalidated and unnormalized — so forensic analysis is possible from event history alone and protocol evolution never requires factory changes. The surface is the substrate for a future UI and for any future supervision intelligence — neither of which is in this bet.

## 2. Problem and evidence

The factory runs increasingly unattended but nobody can see it operating. Answering "what is the machine doing right now" requires reading raw bus tails and job-record files by hand. Answering "what happened in the last 7 days" requires forensic archaeology across evidence directories. Every significant defect in the experiment (SIGKILL self-kill, coverage gaps, auth hardcoding) was found by accident or retrospective, never by observation. The bus already carries every fact — the information exists but is not consultable. Round decisions journalized 2026-12-24: user's control-panel vision, emergent topology, inline metadata, retention-independent projection, two CLI modes, single bet.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Enriched completion facts — raw pass-through**: every actor completion fact emitted after this change (builder implementation.completed, audit verdicts, merge outcomes — wherever an ACP session produced the work) carries the ACP session metadata **verbatim** in its data payload: exactly what the protocol returned (usage object, stop reason, and any other protocol-level metadata), unvalidated, unnormalized, unfiltered. The factory transports; interpretation is the consumer's responsibility (ADR-001). If the ACP protocol evolves, the factory requires no change. Scope boundary: this applies to protocol *metadata* — never the content stream (reasoning text, tool payloads, transcripts), which stays out for size and public-repo hygiene. Additive contract evolution; existing consumers must not break.
2. **Persistent projection**: a consumer process builds and maintains queryable operational state from the bus — chains, jobs, actors, causal lineage, outcomes, escalations — persisting its own state so available history is independent of broker retention. The projection must be rebuildable from scratch within broker retention and must never diverge from bus truth (the bus remains the only source; projection state is derived and disposable).
3. **Emergent topology**: the surface infers which actors/roles exist from bus evidence within the query window. No hardcoded pipeline diagram anywhere; an actor that never emitted in the window does not appear; a new actor role appears without any configuration change.
4. **Python SDK**: the query layer as a library — in-flight operations, date-range queries, per-chain and per-job drill-down including the inline behavioral metadata. This is the product; the future UI consumes it.
5. **CLI with exactly two modes**: `live` — what is in process right now (streaming or near-real-time view of in-flight work); `range` — date-range query over history with drill-down. The CLI must be built on the SDK, never a parallel implementation.
6. **Regression**: tests green; existing chains unaffected (enrichment is additive at emission); economics and behavior pipelines reproducible.

## 4. High-level conceptual solution

The bus is already the truth; this bet makes the truth consultable. The projection is a pure function of the bus plus time; the SDK is the query interface; the CLI is a thin rendering of SDK results. Enrichment moves metadata the runtime already holds at emission time into the event, verbatim — the factory never interprets it, so protocol evolution is invisible to the factory. Derived views (tool counts, behavioral aggregates) live exclusively in consumers: the projection, the SDK, the MP-23 distiller.

## 5. Included scope

- Contract evolution (additive) for completion facts; enrichment implementation at emission points for all actor types.
- The projection process, its persistence, rebuild logic, and divergence safeguards.
- SDK and CLI.
- Documentation (README) for operators: how to run the projection, query modes, honest coverage notes.

## 6. No-gos

- No supervisor intelligence: no alerting, no anomaly detection, no escalation logic, no drift detection — pure observability substrate.
- No UI, web server, or dashboard rendering beyond the CLI text surface.
- No reasoning content, tool payloads, or session transcripts in events or in the projection's committed artifacts — protocol metadata yes, content streams no.
- No validation, normalization, filtering, or field selection of protocol metadata anywhere in the factory emission path — pass-through is verbatim or the bet fails. Absent metadata stays absent (no fabrication, no fallback).
- No hardcoded actor/role topology anywhere in projection, SDK, or CLI.
- No mutation of bus contents or retention configuration — the broker is shared infrastructure; the projection consumes, never administers.
- No coupling of the projection into the actor critical path — chain execution must not depend on the projection running.

## 7. Critical constraints

- Enrichment must not break existing event consumers — additive fields only, schema version evolution per established contract discipline.
- Projection state is disposable truth-derived data: deleting it and rebuilding must produce equivalent state (within broker retention); the projection's own accumulated history beyond broker retention is the one exception, disclosed honestly.
- Secrets hygiene: pass-through is bounded to protocol-level metadata; the implementation must demonstrate the boundary — metadata passes, content streams do not — with evidence over real captured sessions of multiple harness dialects.
- The CLI-as-thin-client discipline: any query logic complexity lives in the SDK so the future UI inherits it.

## 8. Builder freedoms

- Persistence mechanism (sqlite, jsonl, other) within the rebuildable/disposable constraint.
- Projection process topology (standalone service, CLI-embedded catch-up mode, or hybrid).
- SDK API shape and CLI rendering format.

## 9. Rabbit holes and unknowns

- Harness dialect variance means metadata shape varies per harness — this is now the consumer's problem by design (ADR-001); the factory neither knows nor cares. The projection/SDK must handle heterogeneous raw shapes honestly without forcing uniformity.
- In-flight visibility depends on what events exist mid-job — jobs in progress may have little beyond their trigger/dispatch facts; what "in process" can honestly show is bounded by what the bus knows, and that bound is itself a finding to document.
- Broker retention of the current deployment may limit rebuild depth — disclosed, not hidden.
- Ordering/duplication edge cases in projection rebuild — the dedup and causality lessons of prior MPs apply.

## 10. Rejection criteria

Audit rejects if: emitted metadata differs in any way from what the protocol returned (verifiable by comparing event payloads against raw job-record captures); any normalization or field selection exists in the factory emission path; any topology is hardcoded; metadata is estimated rather than native; raw streams leak into events or committed artifacts; projection state can diverge silently from bus truth (no verification or rebuild-equivalence evidence); the CLI implements query logic outside the SDK; enrichment breaks existing consumers; chain execution depends on the projection; claims of in-flight visibility exceed what bus evidence supports.
