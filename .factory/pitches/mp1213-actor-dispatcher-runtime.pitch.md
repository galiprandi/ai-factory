# Full pitch: MP-12/13 — Actor catalog, dispatcher, ephemeral ACP runtime

## 1. Validated final objective

Automate the first link of the factory chain with honest failure handling: a persistent dispatcher watches the bus, matches events against a declarative actor catalog, launches ephemeral containerized ACP agent jobs one at a time, verifies completion through the actor's expected facts, retries with backoff, and escalates to humans through the bus when retries exhaust — proven end to end with a fixture echo actor, without any real production actor yet.

## 2. Problem and evidence

Everything so far is manual. The validated runtime model requires catalog + dispatcher + ephemeral isolated ACP jobs (`.factory/journal/20261217-154010Z-decision-runtime-infrastructure-model.md`); ACP feasibility is spike-proven (`.factory/journal/20261219-160000Z-evidence-acp-feasibility-spike.md`). The intervention model validates `human_intervention.requested`/`resolved` conceptually (`.factory/journal/20261217-154009Z-decision-human-intervention-model.md`). Round decisions journalized: `20261219-164500Z` (failure detection, retries with backoff, escalation as bus fact, dockerized dispatcher) and `20261220-090000Z` (automatic resolution re-dispatch, strict conservative resource limits).

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Intervention contracts**: `human_intervention.requested` v1 and `human_intervention.resolved` v1 payload schemas, registry entries, fixtures — following the established contract pattern. requested: required `summary` + `context` (non-empty strings), optional `options` (array of non-empty strings); caused by the triggering event. resolved: required `resolution` (non-empty string), optional `chosen_option`; caused by the request. Strict schemas, `additionalProperties: false`.
2. **Actor catalog**: declarative versioned artifact declaring actors with catalog identity, actor identity suffix, reacted event types, expected completion fact types, and runtime specification (image, command, limits). Exactly one entry: fixture echo actor reacting to the contract fixture type only. Catalog corruption/unknown types fail closed.
3. **Dispatcher**: persistent service consuming an approved topic (configurable, default events) through a consumer group. Pure type→actor matching. Idempotent dispatch across restarts via local dedup store keyed by event id.
4. **Concurrency**: exactly one job at a time — a launch never starts while another job is running; further matching events wait. Tight per-container CPU/memory limits.
5. **Completion verification**: after a job exits, the dispatcher verifies the expected completion fact appeared on the bus, caused by the triggering event. Exit-error, timeout/hang, or exit-without-expected-fact are all failures.
6. **Retries**: up to 2 retries with configurable backoff (defaults ~1min/5min, small values for evidence) — 3 attempts total per triggering event.
7. **Escalation**: retries exhausted → dispatcher publishes `human_intervention.requested` caused by the triggering event, with summary/context/options, then stops retrying that event.
8. **Resolution loop**: dispatcher consumes `human_intervention.resolved` caused by its request and re-dispatches the original triggering event (dedup cleared for it). Resolution facts are published manually via existing CLI — no new tooling.
9. **Ephemeral runtime**: jobs as `docker run -i` attached subprocesses — ACP stdio crosses the container boundary. Ephemeral, removed after exit, no privileged containers.
10. **Echo fixture actor**: minimal ACP agent (official SDK) in a locally-built image: accepts a prompt embedding the triggering event, emits its expected completion fact (fixture type, to the same topic the trigger came from in evidence), exits. Clearly fixture, never matches real domain types.
11. **Job log retention**: every job produces retained structured logs — launch record, container output capture, protocol exchange summary, outcome — sufficient for post-mortem, in a documented local location.
12. **Dispatcher packaging**: container image + restart-policy deployment documented; evidence may run it as a process.
13. New dependency justified and pinned: `agent-client-protocol` + transitives.
14. README documents catalog format, dispatcher operation, failure/retry/escalation semantics, intervention workflow with CLI commands, log retention, evidence reproduction.

## 4. High-level conceptual solution

Three thin layers — declarative catalog; persistent dispatcher folding bus events into launch decisions with dedup; execution runtime treating `docker run -i <image>` as just another ACP subprocess — plus the honest failure loop: expect facts, verify them, retry with backoff, escalate through the bus, close the loop on resolution.

## 5. Included scope

- Two intervention contracts with fixtures.
- Catalog artifact, validation, echo entry.
- Dispatcher: group consumption, matching, dedup, single-job serialization, completion verification, retries/backoff, escalation emission, resolution re-dispatch, structured logging.
- Ephemeral container runtime over the ACP SDK.
- Echo fixture agent + image.
- Evidence harnesses; README.

## 6. No-gos

- No real production actors or real harness (Devin/OpenCode) containers — MP-14.
- No dedicated intervention tooling/UI — MP-09 stays deferred; existing CLI suffices.
- No deadletter writes or deadletter semantics.
- No supervisor logic, stall detection, or chain awareness — pure type matching + per-trigger retry state.
- No backoff sophistication beyond documented fixed schedule; no infinite retries; no parallelism beyond the one-job rule.
- No additional event types beyond the two intervention types.
- No mutation of MP-01–07 audited implementation beyond integration needs.
- No mechanical evidence writes to events/deadletter.
- No secrets in the repository; no privileged containers.

## 7. Critical constraints

- Consumer groups scoped to the dispatcher; MP-07 substrate posture unchanged.
- Dedup store is infrastructure state, documented as such — resolution re-dispatch must clear entries correctly.
- Expected-fact verification must scope correctly: fact caused by the triggering event, correct type per catalog, on the same bus the dispatcher watches.
- The echo completion write in evidence goes only to smoke — never events.
- Dispatcher fails closed on broker loss, catalog corruption, docker unavailability — visible degradation, never appearing healthy while skipping.
- Dispatcher emitting intervention requests is itself an SDK publish path — same validation guarantees.

## 8. Builder freedoms

- Catalog format details, module layouts, log formats.
- Image build mechanics, base images, exact limit values.
- Dedup store implementation, retry state representation.
- Evidence harness organization, backoff test values.
- How resolution re-dispatch locates the original event.

## 9. Rabbit holes and risks

### Rabbit holes

- Orchestrator abstractions, job queues, parallelism machinery.
- Rich capability matching, priorities, payload routing.
- Observability stacks, metrics, tracing.
- Backoff tuning science.

### Residual risks

- Narrow crash windows can still duplicate a launch despite dedup — accepted v0, documented.
- One-at-a-time serialization means a hung-but-not-timed-out job blocks everything — bounded by timeout limits.
- The dispatcher host needs docker access; containerized dispatcher needs the docker socket — laboratory security posture, documented.
- Fixture echo proves protocol/lifecycle, not real harness behavior in containers — MP-14 carries that risk.
- First persistent component: first always-on operational surface in the lab.

## 10. Empirical done and acceptable evidence

1. Contract fixtures green for both intervention types; harness/corpus aligned.
2. Catalog validation: corrupt/missing/unknown entries fail closed.
3. End-to-end mechanical evidence on smoke: fixture trigger → echo job launched → completion fact verified on smoke → container removed — steps independently verifiable.
4. Failure matrix evidence: crashing container, hung job (timeout), exit-without-fact — each produces retry behavior per schedule, retained logs, and intervention request after exhaustion.
5. Idempotency: dispatcher killed and restarted — no duplicate launch for dispatched events.
6. Resolution loop evidence: exhausted escalation + manually published resolved (via CLI) → re-dispatch happens.
7. Concurrency evidence: two triggers arriving together → strictly one job at a time.
8. Failure-closed evidence: broker-down, docker-unavailable, corrupt catalog — visible degradation.
9. Watermark proof: events exactly 4, deadletter 0 unchanged by all mechanical evidence; smoke delta accounted.
10. Offline suite green; no-network evidence for unit logic; integration reproducible from README.

## 11. Rejection criteria

- Any real production actor or real harness image.
- Any third new event type or dispatcher facts beyond intervention requests.
- Silent failure modes; missing job logs.
- Parallel jobs violating the one-at-a-time rule.
- Non-ephemeral or privileged containers.
- Mechanical writes to events/deadletter.
- Unpinned/unjustified dependencies.
- Resolution loop missing or incorrect dedup clearing.

## 12. Shaper recommendation

**BET** — approved by the user 2026-12-20.
