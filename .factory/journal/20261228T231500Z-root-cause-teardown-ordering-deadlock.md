# 2026-12-28T23:15Z — ROOT CAUSE: factory death is a teardown-ordering deadlock, not serialization

## Summary

Forensic analysis of the 5.5h silent factory death (job `c23c54e4`, chrome MP builder) proves the wedging mechanism is an **inverted teardown ordering deadlock in the ACP process lifecycle** — the connection close waits for pipes that only the subprocess kill can close, but the subprocess kill is sequenced after the connection close. The earlier "serialization stall" framing was incomplete: serialization cost is real but a separate defect (Defect A below); the indefinite wedge is the deadlock (Defect B).

## The forensic chain

1. Checkpoint final stage: `acp-session-incomplete` (written 17:11Z, error `job exceeded timeout_seconds=7200.0`).
2. The next checkpoint write in code order is `acp-transport-teardown-returned` — **never written**. Execution wedged between the two.
3. What lies between: exit of the `async with acp.spawn_agent_process(...)` block — the ACP teardown path.

## Defect B — the deadlock (the killer)

Exit ordering inside `acp.spawn_agent_process` (`.venv/.../acp/stdio.py`):

```
async with spawn_stdio_transport(...) as (reader, writer, process):   # outer
    conn = ClientSideConnection(...)
    try: yield conn, process
    finally: await conn.close()                                       # inner — runs FIRST
```

`conn.close()` (`acp/connection.py`) awaits two unbounded operations:

- `self._transport.close()` → `sender.close()` on the StreamWriter feeding the docker client's stdin — can block indefinitely on pipe close when the peer isn't draining;
- `self._tasks.shutdown()` — waits for the receive loop, which is parked in `readuntil(b"\n")` on the docker client's stdout. EOF never arrives because **the docker client process is still alive**.

Why is the docker client still alive? Because the bounded subprocess teardown — stdin close → terminate → kill, all bounded by `shutdown_timeout=5s` — lives in the OUTER context manager (`spawn_stdio_transport` finally block) and **cannot start until `conn.close()` returns**.

**Circular wait**: `conn.close()` waits for pipe EOF/process death ⟵ the process kill waits for `conn.close()` to return. A timed-out goose agent mid-turn never observes stdin EOF (documented in runtime comments), the docker client stays attached, pipes stay open, and the close path wedges forever. On successful jobs the agent exits by itself and the deadlock never materializes — which is why only timeout paths die this way.

### Corroborating evidence

- Main thread WCHAN `ep_poll`: parked in async IO wait, consistent with the deadlock.
- 9 threads with sustained ~21% CPU: librdkafka background threads spinning in rejoin/fetch loops after the consumer was kicked (MAXPOLL exceeded — logged 17:19Z, the last write before silence). CPU burn is a downstream symptom, not the disease.
- No factory container existed at diagnosis time and no checkpoint writes after 17:11Z: the agent inside stopped streaming shortly after the timeout, but the docker client/connection teardown never unwound.

## Defect A — quadratic checkpoint rewriting (real but separate)

`session_update` fires per ACP message → `checkpoint_callback()` → full serialization of ALL accumulated `protocol_exchanges` (26,719 items, 12.9MB) + `session_updates` (26,714 items, 10MB) → atomic rewrite of the entire file. Cost per job is O(N²) in messages: this job rewrote ~25MB over 26k times ≈ **hundreds of GB of I/O** (process lifetime write_bytes: 532 GB). Beyond the I/O tax and SSD wear, each rewrite is an ever-growing json.dumps on the event-loop thread that progressively slows the job itself; on an 8h build it would become the dominant cost. It also makes checkpoints huge, which amplifies every other failure-path cost.

## Why previous readings were wrong-ish

The earlier "serialization stall" diagnosis observed high CPU after container removal and attributed it to json serialization. Consistent with today's evidence, the CPU was librdkafka thread churn plus (in earlier episodes) possibly in-flight quadratic rewrites draining. The minutes-scale "stalls" that eventually recovered were likely cases where the agent HAD exited, so the deadlock resolved slowly through pipe teardown races; the indefinite cases are true deadlock.

## Implications for the fix pitch (shaping input)

1. **Teardown ordering**: process termination must not wait for graceful connection close when the session is already timed out/failed — kill the subprocess FIRST (or concurrently), then close connection state with bounded waits. Minimal correct fix in our runtime: on the timeout path, remove the container / kill the client process before exiting the transport context, or wrap `conn.close()` in a bounded wait and let the outer teardown proceed. Because the ordering lives inside the `acp` library context manager, the runtime may need to stop using the combined context manager on the failure path or contribute upstream.
2. **Bounded everything**: every await in teardown paths needs a timeout; unbounded waits are factory-death bugs by definition.
3. **Checkpoint cost**: decouple progress persistence from full-payload rewrites — append-only journal or capped/truncated payload retention (keep head+tail, not every message), and never rewrite quadratic data per message.
4. **Liveness supervision**: custody must detect progress silence (no events/job progress in bounded windows), not just process existence — this episode had a live process and a dead factory for 5.5h.

## Operator error addendum (2026-12-28T23:40Z)

First MP-31 registration used `--base-branch penguin` — an error: remote `penguin` exists but is stale (pre-MP-28/29), so a builder on it would patch old runtime code and open a PR to the wrong branch. Intake events are immutable once published. Correction: second registration published with `base_branch main` (the validated activation path: merge to main → operator sync into local penguin → restart). The wrong chain will be abandoned as superseded at its first human-decision point (merger escalation or any intervention). Lesson for registration discipline: verify base-branch semantics before registering — the reactor makes release immediate for dependency-free work, so there is no grace window. Double rate-limit cost accepted as the price of correctness.
