# Pitch: MP-14 — Builder v1, first real actor

## 1. Validated final objective

The factory automatically turns an approved pitch into a real pull request: the dispatcher reacts to `pitch.approved`, prepares a credential-free workdir through the MP-11 adapter, launches an ephemeral container running the real Devin CLI harness over ACP, the agent implements and commits locally, and the deterministic delivery layer inspects the diff, pushes the branch, opens the PR, and emits `implementation.completed` — proven end to end with a real first increment of the Sudoku PWA in `galiprandi/sudoku`.

## 2. Problem and evidence

Infrastructure is proven with a fixture echo actor (MP-12/13 audit PASS); the GitHub credentialed boundary is proven against real GitHub (MP-11 audit PASS). What does not exist: a real AI actor doing real work. Round decisions journalized (2026-12-21): Devin CLI harness with local auth moved in, model swe-2-1-medium; runtime emits completion facts on mechanical delivery only — semantics belong to the Auditor; mediated MCP-over-ACP channel, v1 minimal (one tool); unrestricted egress accepted as documented laboratory risk.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Builder catalog entry**: real entry in the actor catalog reacting to `pitch.approved.v1`, with runtime spec for the builder image, generous real-build timeout, and git delivery configuration capability.
2. **Pitch routing block**: approved pitch texts for automated work carry a machine-readable fenced block (documented format) with at least target repository and base branch. The dispatch path parses it deterministically and fails closed (no dispatch) if absent or invalid — never guesses.
3. **Delivery wrapper in the dispatch/runtime layer**: for git-enabled actors, the job lifecycle becomes: prepare_workdir (MP-11 adapter) → mount workdir into the container → run agent → after exit, inspect_diff → push_branch → open_pr. Policy violations or empty delivery are failures flowing into the existing retry/escalation machinery unchanged.
4. **Mechanical completion emission**: after verified delivery (branch pushed, PR opened), the runtime emits `implementation.completed` caused by the triggering `pitch.approved`, with repository/branch/commit and the PR reference inside the summary (contract v1 unchanged). If the agent exits with no delivered changes, that is non-delivery failure — retry/escalate per MP-12/13.
5. **Builder image**: container image with the Devin CLI installed, driven over ACP stdio by the existing runtime. Devin authentication is injected at runtime from the host's local auth material — never baked into the image, never in the repository, never in logs. Model selection swe-2-1-medium documented.
6. **Mediated MCP channel v1**: exactly one tool, `request_human_help` — the agent can escalate with context; the mediation/validation logic lives host-side and publishes through the existing validated SDK path; the in-container component is a dumb pipe. Wire mechanics over ACP are builder freedom within this constraint.
7. **Prompt construction**: the agent receives the approved pitch text plus precise working instructions (workdir location, commit-locally discipline, identity already configured, no credential access, no push — delivery is not its job). Documented template.
8. **End-to-end evidence**: a real small Sudoku PWA increment pitch (shaper-authored, stored as artifact) is approved via the existing manual CLI ingest; the automated chain produces a real PR on `galiprandi/sudoku` with agent-authored commits bearing the actor identity; evidence artifacts capture the dispatch record, job logs, diff inspection, push, PR, and the emitted fact chain on the bus.
9. **Negative evidence**: at least one mechanical non-delivery run (or harness-level simulation) proving no-completion-fact + retry/escalate behavior with a real harness job.
10. README documents the builder actor operation, routing block format, prompt template, auth injection, evidence reproduction, and the accepted egress risk.

## 4. High-level conceptual solution

Same three layers as MP-12/13, now with a real occupant: catalog gains a production entry; the runtime grows a git-delivery lifecycle wrapper around the ACP job for actors declared git-enabled; the adapter does all credentialed operations. The agent inside is pure compute: code in, commits out, one mediated help channel, nothing else.

## 5. Included scope

- Catalog production entry + routing block parsing with fail-closed validation.
- Delivery lifecycle wrapper integrating MP-11 adapter operations into the dispatch flow.
- Mechanical completion fact emission.
- Builder image construction with Devin CLI + runtime auth injection.
- Mediated `request_human_help` MCP tool end to end (in-container pipe, host-side validation/publish).
- Prompt template; evidence pitch artifact for the Sudoku increment; evidence harnesses; README.

## 6. No-gos

- No semantic validation of agent work anywhere in the runtime/dispatcher — that is the Auditor actor's future job (MP-15).
- No Auditor/Merger automation, no merge capability — PRs stay open for humans.
- No new event types or contract modifications.
- No generic emit-event MCP surface, no progress-notes tooling — exactly one tool.
- No network restriction machinery (accepted risk, documented).
- No mutation of MP-01–13 audited behavior beyond integration needs; MP-11 adapter internals unchanged except defect fixes.
- No Devin auth material in the repository, in the image, in logs, or in evidence artifacts.
- No force-push, no merge operations, no writes outside the target repository.
- No parallel job execution — serial posture unchanged.

## 7. Critical constraints

- The workdir invariant of MP-11 must survive end to end: evidence includes the credential-free scan of the real agent workdir.
- Auth injection must not weaken the redaction posture: auth material never appears in job logs or evidence.
- The completion fact must causally chain to the triggering pitch.approved and carry real delivery references.
- Dispatcher failure semantics of MP-12/13 (verify, retry, escalate, resolution loop) must compose with the delivery wrapper — not be bypassed by it.
- The mediator validates `request_human_help` payloads against the existing human_intervention contracts before publishing.

## 8. Builder freedoms

- Image construction mechanics, base image, Devin CLI install method, auth injection mechanism (mount vs env).
- MCP-over-ACP wire mechanics, in-container pipe implementation, host-side mediation service placement.
- Prompt template exact wording; routing block exact format (documented).
- Delivery wrapper module layout; how the dispatcher learns an actor is git-enabled (catalog schema extension is allowed for this need).
- Evidence organization; timeout/limit values within the generous real-build envelope.
- Whether negative evidence uses a scripted non-delivering prompt or a controlled failure injection.

## 9. Rabbit holes and unknowns

- Devin CLI behavior inside a container (install surface, auth token format, swe-2-1-medium selection mechanics) is genuinely unknown — timebox discovery, document findings, escalate if the harness cannot run containerized.
- ACP MCP server wiring specifics may differ per harness — if Devin's ACP does not support client-supplied MCP servers, report back instead of inventing a workaround beyond the dumb-pipe constraint.
- Agent behavior is non-deterministic: evidence tolerates retry loops; what must be deterministic is the factory machinery around it.

## 10. Rejection criteria

Audit rejects if: auth or credential material appears in repo/image/logs/evidence; the runtime performs semantic judgment of work quality; completion facts emit without verified mechanical delivery; the bus or broker is reachable from inside the container; any contract is mutated; scope creeps into Auditor/Merger/validation territory; the credential-free workdir invariant is weakened; evidence is mechanical-only without a real agent-built PR.
