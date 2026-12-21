# Pitch: MP-15 — Auditor v1, first semantic validation actor

## 1. Validated final objective

The factory closes the quality loop: when the Builder emits `implementation.completed`, an ephemeral containerized Auditor agent independently evaluates the delivered work against the original pitch — reading the diff and executing the code inside its sandbox — and the runtime emits a validated `audit.completed` fact; rejects re-dispatch the Builder with the findings as correction context within a bounded budget, escalating to humans when exhausted — proven end to end on the real Sudoku PRs.

## 2. Problem and evidence

MP-14 proved mechanical delivery but nothing validates semantic quality automatically: the factory can ship confident garbage as long as files change. The validated model (2026-12-17) assigns business-intent validation to the semantic Auditor, separate from deterministic validators. Round decisions journalized (2026-12-21): reject re-dispatches Builder with findings, bounded then escalated; the Auditor may execute code inside its container as evidence-for-judgment.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Auditor catalog entry**: reacts to `implementation.completed.v1`, runtime spec for an auditor image (same Devin harness lineage, swe-2-1-medium), git-read capability via the MP-11 adapter.
2. **Audit input acquisition**: the deterministic delivery layer fetches the audit input — the pitch text (causal chain lookup), the delivered diff, and the repository state at the audited commit — through the adapter's credentialed boundary, into a credential-free audit workdir. The agent never touches credentials.
3. **Audit prompt construction**: the agent receives the pitch text, the diff, the repository state, and precise instructions: evaluate business intent, acceptance criteria, scope adherence, pitch constraints — explicitly NOT code style/quality/security. It may execute the code inside its container. Documented template.
4. **Verdict emission path**: the agent writes a structured verdict artifact (verdict + findings) to a designated output location; the runtime validates it mechanically (schema-conformant, non-empty, causally bound) and emits `audit.completed` caused by the triggering `implementation.completed` fact, carrying the audited commit. Invalid/absent verdict = non-delivery failure → existing retry/escalation machinery.
5. **Correction loop**: an audit reject re-dispatches the Builder with a correction prompt containing the original pitch, the audit findings, and continuation instructions on the SAME branch/PR (additional commits, single review thread). Bounded: at most 2 correction cycles per implementation chain (3 builder runs total), then escalate to human with full context. Pass requires no further action in v1.
6. **Causal chain integrity**: correction-cycle facts chain causally — each new implementation.completed caused by the audit-reject-triggered re-dispatch lineage, auditable in the projection.
7. **End-to-end positive evidence**: the existing real PR #2 on galiprandi/sudoku (or a fresh increment PR) is audited by the automated chain — verdict emitted, causally correct, with the agent's execution evidence captured.
8. **End-to-end negative/correction evidence**: a deliberately deficient increment pitch (shaper-authored artifact) produces work the Auditor rejects; the correction loop fires, the Builder corrects, and either the chain converges to pass or the bounded budget exhausts into exactly one escalation — whichever occurs, evidenced honestly.
9. README documents the auditor operation, prompt template, verdict artifact format, correction-loop semantics, evidence reproduction.

## 4. High-level conceptual solution

Same actor pattern as the Builder — catalog entry, ephemeral container, mediated runtime — but input flows reverse: the factory delivers context TO the auditor (pitch + diff + repo state) and the agent's only output is a validated verdict artifact. The correction loop is dispatch choreography, not new machinery: rejection becomes a new trigger for the Builder carrying feedback.

## 5. Included scope

- Auditor catalog entry, image, prompt template, verdict artifact format.
- Audit input acquisition through the adapter (read operations; adapter extension for read-only fetch/diff if needed).
- Verdict validation + emission path in the runtime.
- Correction-loop dispatch choreography with bounded budget and escalation.
- Deficient-pitch evidence artifact; evidence harnesses; README.

## 6. No-gos

- No deterministic validators (tests/lint/security gates as factory actors) — separate future pitch.
- No merge capability — PRs still close only by humans; Merger is future.
- No new event types or contract mutations (audit.completed v1 already exists).
- No semantic judgment in any deterministic component — verdicts come only from the agent, validated mechanically.
- No quality/style/security auditing instructions in the auditor prompt — business intent only, per the validated separation.
- No unbounded correction loops; no parallel job execution.
- No mutation of MP-01–14 audited behavior beyond integration needs.
- No credentials in containers, images, logs, or evidence — unchanged invariant.

## 7. Critical constraints

- The audit input must be exactly what the pitch demands: the pitch text causally upstream of the implementation.completed being audited — never a stale or wrong pitch.
- Verdict validation must reject malformed verdicts without emitting anything.
- Correction cycles must not reset the MP-12/13 technical-retry budget semantics — the two budgets are distinct and documented.
- Audit workdir gets the same credential-free scan evidence as builder workdirs.

## 8. Builder freedoms

- Verdict artifact exact format and output-location mechanics.
- Audit input packaging layout inside the container.
- Correction-loop state representation (extension of dedup/chain store allowed).
- How the correction prompt composes pitch + findings + continuation instructions.
- Adapter read-operation extension shape, if needed.
- Evidence organization; timeout values within generous audit envelope.

## 9. Rabbit holes and unknowns

- LLM audit quality is inherently non-deterministic: the Auditor may pass deficient work or reject good work noisily. Evidence must capture real behavior honestly; the pitch does not require a specific verdict outcome, only correct machinery — but if the auditor is systematically useless, report it instead of gaming evidence.
- Executing arbitrary agent-written code inside the auditor container is the accepted-risk surface — sandboxed and credential-free, documented.
- Causal-chain bookkeeping across correction cycles may stress the MP-07 projection — defects found there are in-scope corrections if integration-required.

## 10. Rejection criteria

Audit rejects if: verdicts emit without mechanical validation or with wrong causation; the correction loop is unbounded or pushes to a different PR thread; the auditor prompt includes quality/security scope; any credential material appears in containers/evidence; deterministic components acquire semantic judgment; evidence is simulated rather than real agent audits; the audit input doesn't match the causal pitch.
