# Pitch: bounded teardown ordering — the factory must survive every job timeout

## 1. Validated final objective

When any actor job exceeds its timeout — or fails mid-session in any way that leaves the agent process unresponsive — the dispatcher's failure path completes in bounded time (seconds, never minutes), records the failure, removes the container, and continues processing. The factory can never again enter the silent indefinite wedge that killed it for 5.5 hours on 2026-12-28. Success-path behavior and the MP-21 completion-durability ordering are unchanged.

## 2. Problem and evidence

Root cause fully established in `.factory/journal/20261228T231500Z-root-cause-teardown-ordering-deadlock.md`:

**Teardown-ordering deadlock (the killer).** In `ai_factory_runtime/runtime.py` the job runs inside `async with acp.spawn_agent_process(...)`. The library's exit ordering is inverted for failure paths: the inner `finally` runs `await conn.close()` BEFORE the outer subprocess teardown (stdin close → terminate → kill, bounded by `shutdown_timeout`). But `conn.close()` itself awaits unbounded operations — the sender pipe close and the task-group shutdown whose receive loop is parked in `readuntil` on the docker client's stdout. Those pipes only close when the process dies, and the process kill cannot start until `conn.close()` returns: circular wait, eternal deadlock. A timed-out goose agent mid-turn never observes stdin EOF (documented in runtime comments), the docker client stays attached forever. Success jobs never hit it because the agent exits by itself — which is why exactly and only timeout paths kill the factory. Forensic proof: checkpoint of job `c23c54e4` ends at stage `acp-session-incomplete` and never reaches `acp-transport-teardown-returned`; main thread parked in `ep_poll`; 5.5 hours of silence with zero bus events.

**Contributing design fact.** All teardown-path awaits in runtime.py and in the failure path must be bounded; today several are not, and any single unbounded await is a factory-death bug by definition.

**Explicitly out of scope** (separate follow-up MP, same journal): the quadratic full-file checkpoint rewrite per session update (hundreds of GB of I/O per long job) and liveness supervision of the dispatcher. Do not touch checkpoint format or retention semantics in this pitch beyond what the deadlock fix mechanically requires.

## 3. Appetite: scope budget

Small, surgical factory-runtime correction. One execution-path refactor in `runtime.py` plus regression coverage. No architecture changes, no library vendoring.

## 4. High-level conceptual solution

Invert the dependency: process death must never wait for graceful connection close on failure paths. On the timeout/failure path, termination of the client process and removal of the job container happen FIRST (or concurrently), so pipes EOF, the receive loop ends, `conn.close()` completes, and the bounded outer teardown unwinds as designed. If the combined `acp.spawn_agent_process` context manager cannot express that ordering, stop using it on this path and compose the transport/connection lifecycle in runtime code with correct ordering and bounded waits — the library remains unmodified. Additionally audit every await in the teardown/failure path (mediator stop, stderr collection, connection close, container cleanup) and bound each one.

## 5. Included scope

- `ai_factory_runtime/runtime.py` execution/teardown path changes implementing the ordering and boundedness above.
- Regression tests in `tests/test_runtime.py` using the existing fake-spawn/socketpair harness style, extended with a stubborn-agent fixture (agent never exits, never observes stdin EOF, keeps the pipe open).
- Focused unit coverage for the boundedness of each teardown step where mechanically testable.
- `validate.sh` green.

## 6. No-gos

- No vendoring, forking, or patching of the `acp` library inside the repo; no dependency upgrade of `acp` as the fix mechanism.
- No behavior change on success paths: session capture ordering, completion durability semantics (capture persisted before teardown), usage accounting, and the post-capture teardown-death semantics validated by MP-21 all stay exactly as they are.
- No checkpoint format/retention redesign (quadratic rewrite is a separate MP).
- No changes to dispatcher reconciliation, retry budgets, escalation machinery, or event contracts.
- No new dependencies.

## 7. Critical constraints

- The fix must handle the real failure mode, not only the happy teardown: the regression fixture must reproduce an agent that is mid-turn, unresponsive, holds stdout open, and ignores stdin EOF — the exact conditions of the forensic case.
- Bounded means mechanically bounded: every teardown step has an explicit timeout and the total failure-path completion after timeout is bounded in seconds.
- Container hygiene preserved: the uniquely named job container is removed on the timeout path exactly as today (`docker rm -f` semantics), never touching unrelated workloads.
- The kill-first ordering must not destroy evidence: everything already captured before teardown (checkpoint stages, protocol result when present) is preserved exactly as today.

## 8. Builder freedoms

- Exact composition strategy (pre-exit process kill inside the timeout handler vs manual composition of transport/connection lifecycle vs hybrid).
- Exact timeout values for each bounded step, within reason (seconds, not minutes).
- Test harness construction details within the existing style.
- Internal refactors of the execution function that make the ordering explicit, provided behavior on success paths is unchanged.

## 9. Explicit rejection criteria

Reject if any of these occur:

- the stubborn-agent regression test is absent, or does not actually reproduce the unresponsive-mid-turn conditions;
- any teardown-path await remains mechanically unbounded without a documented justification;
- the fix depends on modifying, vendoring, or upgrading the `acp` library;
- success-path behavior changes in any observable way (existing tests are the first line of evidence);
- checkpoint format or retention semantics change;
- `validate.sh` is not green;
- the container is not removed on the timeout path, or unrelated containers can be affected.

## 10. Empirical done criteria

1. New regression test: a stubborn-agent job exceeding its timeout completes the full failure path (timeout outcome recorded, final checkpoint stage reached, container cleanup executed) within a mechanically asserted bounded time budget — orders of magnitude below the 5.5-hour failure mode; test asserts the bound.
2. The regression test fails on the pre-fix code path when applied to it (demonstrated by construction or documented evidence), proving it covers the real deadlock.
3. Existing teardown-durability tests (`test_post_capture_teardown_sigkill_does_not_invalidate_session` and neighbors) pass unchanged.
4. `validate.sh` green, including the offline no-network suite.

## 11. Shaper recommendation: BET

Factory-critical defect with fully established root cause, surgical scope, existing test harness to extend, and a clear regression-proof criterion. The current in-flight chrome builder is exposed to exactly this failure mode until this merges; every long build is a factory-death lottery until then.
