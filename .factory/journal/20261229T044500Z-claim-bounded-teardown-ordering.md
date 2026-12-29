---
type: claim
created_at: 2026-12-29T04:45:00Z
author: builder
tags: [runtime, teardown-ordering, deadlock, bounded-teardown, timeout, container-hygiene]
related: [20261228T231500Z-root-cause-teardown-ordering-deadlock]
supersedes: null
---

# Implementation claim — bounded teardown ordering: the factory survives every job timeout (claim, not acceptance evidence)

## Context

Approved pitch: when any actor job exceeds its timeout — or fails mid-session leaving the
agent process unresponsive — the dispatcher's failure path must complete in bounded time
(seconds, never minutes), record the failure, remove the job container, and continue
processing. Root cause (fully established, restated in the pitch): the installed `acp`
transport's exit ordering is inverted for failure paths — the graceful connection close
runs BEFORE the library's own subprocess teardown (stdin close → terminate → kill, bounded
by `shutdown_timeout`), and that close awaits unbounded work (sender pipe close, task-group
shutdown parked in `readuntil` on the docker client's stdout). The pipes only reach EOF when
the process dies; the kill only starts when the close returns: circular wait, eternal
deadlock. Forensic signature: checkpoint of job `c23c54e4` frozen at
`acp-session-incomplete`, never reaching `acp-transport-teardown-returned`; 5.5 hours of
silent dispatcher wedge on 2026-12-28.

Provenance note for the auditor: the pitch's referenced root-cause journal file
(`20261228T231500Z-root-cause-teardown-ordering-deadlock.md`) is not present on the base
branch of this repository; the pitch itself restates the root cause in full and is the
source of truth used here. Additionally, commits implementing exactly this pitch
(`03437fa`, `77211e8`, `41d1824`, authored by this builder identity on this exact base
commit `c7f7803`) were already present in the repository's object store on an unmerged
remote branch — evidently a prior builder session for the same approved pitch whose
delivery did not complete. This session adopted that work only after full independent
review and re-verification of every claim it makes (all verification below was executed
fresh in this session, including the pre-fix demonstration).

## Entry (builder implementation claim)

Implemented exactly the approved scope, in three adopted commits plus this claim:

- **`c707fe4` — kill-first, bounded failure-path teardown in `ai_factory_runtime/runtime.py`.**
  The transport context manager is entered/exited manually (`__aenter__`/`__aexit__`)
  instead of through `async with`, so the runtime owns ordering and bounds. On every
  failure path (timeout or mid-session failure) the attached client process is killed and
  the uniquely named job container force-removed (`_force_teardown_failed_job`) BEFORE the
  graceful close, so the pipes reach EOF, the receive loop ends, the close completes, and
  the bounded outer teardown unwinds. Every wait on the failure/teardown path is now
  mechanically bounded: spawn startup 30s, process kill/reap 2s, container removal 3s
  (explicit `subprocess` timeout), stderr collection 1s, transport context exit 30s
  (3x the library's own worst-case graceful unwind so it can never reclassify a
  healthy-but-slow success teardown). A wedged close that survives even kill + removal is
  abandoned at the exit bound and flagged additively as
  `transport_teardown_exceeded_bound: true` with all captured evidence retained.
- **`abace53` — regression tests in `tests/test_runtime.py` (`RuntimeBoundedTeardownTest`).**
  Stubborn-agent fixture: mid-turn forever (prompt never returns), stdout/stderr held
  open, stdin EOF never observed, SIGTERM ignored; the spawn fake faithfully models the
  installed library's inverted exit ordering (graceful close before any subprocess
  teardown, parked until the child's stdio EOF). The main regression test runs a timed-out
  stubborn agent and mechanically asserts: failure path completes inside a bounded
  wall-clock budget (daemon-thread join timeout keeps any regression bounded), timeout
  outcome recorded, final checkpoint stage `host-runtime-finalized` reached, exactly one
  force-removal of exactly `ai-factory-job-<job_id>`, and kill-before-close ordering
  evidence. Companion tests prove: the fixture deadlocks when no effective kill breaks the
  circular wait (the pre-fix behavior), a never-returning close is still bounded by the
  exit bound, a never-entering spawn is bounded, the kill/reap wait is bounded, container
  removal carries an explicit timeout and fails soft, and the success path performs no
  kill with unchanged outcome/capture semantics.
- **`359e542` — README section** documenting the root cause, the kill-first bounded
  failure path, the bound rationale, and the offline regression coverage, placed beside
  the MP-21 durability section it refines.

No-gos respected: the `acp` library is not modified, vendored, forked, or upgraded (the
fix is expressed entirely in runtime code; `agent-client-protocol==1.1.0` is untouched).
Success-path behavior is unchanged (existing tests are the first line of evidence; no
kill-first on success; the transport exit is the same call `async with` made; session
capture ordering, MP-21 completion-durability semantics, usage accounting, and
post-capture teardown-death classification untouched). Checkpoint format and retention
semantics unchanged (one additive boolean field only). No dispatcher reconciliation,
retry, escalation, or event-contract changes. No new dependencies.

## Verification evidence (this session, sandbox-disclosed)

This builder sandbox has no network access, no pip, and none of the pinned third-party
wheels installed (`acp`, `confluent_kafka`, `jsonschema`, `pydantic` are absent). To verify
anything at all, this session built local-only import stand-ins outside the repository
(`/tmp`, never committed, never referenced by committed code) sufficient for the runtime
test module, and applied the repository's own no-network block verbatim
(`tests.no_network_runner.install_network_block`). All numbers below were produced under
those conditions; `validate.sh` in a real dependency environment is the remaining
acceptance step for the auditor/CI.

1. `tests.test_runtime` (13 tests: 6 pre-existing + 7 new) — **13/13 OK** under the
   repository no-network block, fixed runtime.
2. **Pre-fix demonstration (pitch done criterion 2).** The new test class applied to the
   pre-fix `runtime.py` (restored from base commit `c7f7803`): **4 FAIL + 3 ERROR, all
   detected in bounded time** (whole class 34s). The main regression test failed with
   exactly the deadlock it must catch: "REGRESSION (teardown-ordering deadlock): the
   timeout failure path did not complete; the dispatcher would wedge silently again".
   The deadlock-reproduction test showed the pre-fix runtime performs zero process kills
   and the transport close never returns (the forensic signature).
3. **Full discoverable suite comparison.** Full offline discovery (591 → 598 tests with
   the new class) with the local stand-ins: the FAIL/ERROR set is **identical** before and
   after the change except for the 7 new tests (fail pre-fix, pass post-fix) — zero
   collateral regressions. The remaining 85 failures are identical sandbox-environment
   artifacts (faithless `jsonschema`/`confluent_kafka` stand-ins, missing wheels) present
   in the same form at the base commit `c7f7803`, which is the CI-validated green base
   merged as PR #5.
4. `test_post_capture_teardown_sigkill_does_not_invalidate_session` and its neighbors pass
   byte-identically (the durability test file content is unchanged; the test commit adds
   lines only).

## Teardown-path await-boundedness audit (pitch section 4)

| await on failure/teardown path | bound |
| --- | --- |
| transport `__aenter__` (spawn startup) | 30s (`SPAWN_STARTUP_TIMEOUT_SECONDS`) |
| agent drive (`initialize`/`new_session`/`prompt`) | job timeout (`actor.runtime.timeout_seconds`) |
| failed-job process kill + reap (`wait()`) | 2s (`PROCESS_KILL_WAIT_SECONDS`) |
| job container removal (`docker rm -f`) | 3s explicit subprocess timeout (`CONTAINER_REMOVE_TIMEOUT_SECONDS`) |
| transport `__aexit__` (covers `conn.close()` + library stdin-close/terminate/kill chain) | 30s (`TRANSPORT_TEARDOWN_TIMEOUT_SECONDS`) |
| stderr collection | 1s (`STDERR_COLLECT_TIMEOUT_SECONDS`) |
| post-transport container removal retry (timeout path only, first attempt failed) | 3s |
| checkpoint/log writes, usage accounting | synchronous file I/O, no awaits |
| mediator stop (dispatcher-side, per job) | synchronous `ThreadingHTTPServer.shutdown()`, bounded by `serve_forever`'s 0.5s poll interval; lives in dispatcher code outside this pitch's included scope (runtime.py), so left untouched |

Worst-case pathological failure-path completion after a timeout (kill works, close wedges
anyway, backstop fires): 2 + 3 + 30 + 1 ≈ 36s — well under a minute, mechanically bounded
at every step. Typical completion is immediate: the kill-first ordering is what lets the
graceful close return at all.

## Engineering-judgment resolutions (surfaced, not silently reconciled)

1. **Adoption of the prior session's commits** — described in the provenance note above;
   verified line-by-line and re-tested fully in this session before adoption.
2. **Kill-first fires on every failure path**, per the approved solution ("On the
   timeout/failure path, termination of the client process and removal of the job container
   happen FIRST"). Mechanical consequence: a mid-session protocol-failure job now also gets
   one bounded `docker rm -f` of exactly its own uniquely named container (previously only
   timeout and post-capture-teardown-death paths removed it, relying on `--rm`). This is a
   hygiene superset on failure paths only, never touches unrelated workloads, and no
   success-path behavior changes.
3. **The `transport_teardown_exceeded_bound` boolean** is the only new job-record/checkpoint
   field (additive, `false` on success); no existing field, stage name, or ordering changed.
4. **`validate.sh` full green could not be established in this sandbox** for lack of the
   pinned wheels and any way to install them; the strongest locally establishable
   equivalents are recorded above. This criterion must be confirmed in the real dependency
   environment (repository CI) — this claim does not assert it.
