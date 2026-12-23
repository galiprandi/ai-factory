# Interim preservation: MP-21 first builder's analysis (builder died before producing)

The first MP-21 builder stopped before any repository modification — no commits, no edits, no tests (appears to be another infrastructure/interruption death; this is itself resilience-relevant data: TWO builder deaths in two MPs). Its analysis is preserved here verbatim-by-summary because it is too valuable to lose:

## Root-cause hypothesis for the post-completion SIGKILL pattern (strong, unconfirmed)

- `ai_factory_runtime/runtime.py` invokes `acp.spawn_agent_process(..., transport_kwargs={"shutdown_timeout": 0.5})`.
- The installed ACP transport (`.venv/lib/python3.14/site-packages/acp/transports.py:97-112`) closes stdin, waits only `shutdown_timeout`, then escalates terminate() and finally kill().
- MP-20 logs show successful PromptResponse (end_turn, full usage) immediately before teardown; timing consistent with the transport's two ~0.5s shutdown escalation windows.
- Therefore the SIGKILL was very likely SELF-INFLICTED ACP teardown escalation of the attached docker run client/process — not container death invalidating the session, and not necessarily a host/power-loss artifact. The runtime's own comment acknowledges the agent normally remains alive after returning its prompt response, so a 0.5s shutdown window makes kill-escalation nearly certain for slow-exiting agents.
- Still requires explicit confirmation/evidence capture.

## Durability gap confirmed

- runtime.py writes the structured job log only after `_run_async` returns and teardown completes (runtime.py:514-519) — mid-session or post-session/pre-teardown death loses usage/session evidence.

## Idempotence gaps inventoried

- `open_pr` already idempotent (existing-open-PR lookup).
- `push_branch` not explicitly remote-state reconciling after uncertain push.
- `merge_pr` not idempotent across kill-after-merge-before-publication (rerun sees PR closed, not open).
- Merger bus terminality gate (dispatcher.py:933-949) covers already-published merge.completed only, not the merge execution/publication window.

## Meta-observation for the resilience round

This is the second builder death in as many MPs (MP-20: power loss; MP-21: unknown interruption) — construction-layer fragility is now empirically the dominant failure mode of the experiment itself. Checkpoint discipline mitigates loss but the recurrence is data.
