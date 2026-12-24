# Pitch: MP-23 — behavioral visibility: what happens inside the actors

## 1. Validated final objective

The factory gains visibility into what happens inside its actors: the raw ACP behavioral streams (already captured, currently undistilled) become distilled machine-readable behavioral facts per job and per chain — one corpus serving two consumers: machineconsumers in shadow mode and a human-readable surface. A shadow experiment measures whether behavioral facts would have changed real factory decisions, producing evidence for or against future active consumption.

## 2. Problem and evidence

The factory's actors are black boxes that deliver or don't. The MP-20 exploration proved the streams are rich (reasoning chunks, tool calls with parameters, permission requests, iteration structure) and the runtime already captures them raw into job records — but nothing distills or consumes them. Today nobody can answer: did the builder struggle? loop? go off-scope? use unexpected tools? The arbiter judges diffs blind to how they were produced; the human supervisor reads outcomes blind to process. Round decisions journalized 2026-12-24: both consumers in layers, shadow-mode adjudication.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Behavioral distillation**: a deterministic distiller transforms raw ACP session updates into structured behavioral facts per job — coverage including: iteration/turn structure, tool-call inventory (kinds, counts, targets), permission requests, thinking-vs-acting ratio, error/retry signals within the session, usage per phase. Harness-agnostic core schema with vendor enrichment isolated (the dialect variance documented in MP-20/22 is real input).
2. **Chain-level behavioral picture**: per-chain aggregation — the behavioral story of a chain (build behavior, audit behavior, arbitration) as one queryable artifact.
3. **Human surface**: a readable rendering of the same facts — the operator can inspect any chain's behavioral story without reading raw protocol dumps. Format is builder freedom but must be generated from the machine-readable facts, never a parallel hand-edit.
4. **Retroactive distillation**: the distiller runs over existing job-record history — the behavioral corpus covers past chains, not just future ones. Honest bound: operator-local custody of full logs means the retroactive corpus covers what is actually retained; gaps disclosed.
5. **Shadow experiment**: define 2-3 real decision questions behavioral data could inform (candidates: arbiter risk judgment informed by builder process; anomaly detection of looping/stuck agents; audit rigor assessment from auditor behavior). For a window of real chains, compute what the behavioral facts show and record whether the shadow signal would have agreed/disagreed with the actual decision — published as evidence, changing nothing.
6. Regression: tests green; economics pipeline reproducible; no perturbation of actors.

## 4. High-level conceptual solution

The factory already captures everything and consumes nothing. Distillation is compression with a schema; the schema is designed backwards from decision questions, not forwards from data availability.

## 5. Included scope

- The distiller, schema, chain aggregation, human surface, retroactive corpus, shadow experiment.
- Instrumentation adjustments strictly needed for complete capture (should be minimal — capture exists).

## 6. No-gos

- No active decision changes — shadow only; no actor behavior modification based on behavioral data in this MP.
- No new bus event contracts unless strictly necessary — prefer artifacts; if bus facts are needed, minimal and justified.
- No publishing of raw reasoning text in the public repo beyond bounded excerpts — distilled facts yes, full thought-streams no (signal-to-noise and hygiene).
- No schema designed by data-availability convenience — the schema answers decision questions.
- No fabricated completeness — harness dialect gaps are coverage findings, not smoothed over.

## 7. Critical constraints

- The distiller must be deterministic and offline — rerunnable over the same input producing the same facts.
- Behavioral facts must never contain secrets — reasoning text can mention anything; the distillation must be evidence-safe for the public repo.
- Custody honesty: full raw streams stay operator-local per established practice; committed corpus is the distilled facts plus reproducibility linkage.

## 8. Builder freedoms

- Schema details within decision-question discipline; human surface format; shadow question selection refinement.
- Whether distillation runs as a pipeline script, a factory-adjacent service, or other — but never inside actor critical path.
- Corpus storage layout.

## 9. Rabbit holes and unknowns

- Harness dialect variance (MP-22 evidence) may make unified schema genuinely hard for some dimensions — honest partial coverage beats forced uniformity.
- Retroactive corpus completeness depends on operator-local retention — gaps are expected and disclosed.
- The shadow experiment may produce null results (behavioral data changes nothing) — that is a valid, valuable finding, not a failure.

## 10. Rejection criteria

Audit rejects if: the schema cannot be traced to decision questions; human surface and machine facts can diverge (parallel implementations); shadow signals are fabricated or post-rationalized; raw thought-streams leak into public artifacts; retroactive coverage claims exceed retained evidence; actors are perturbed.
