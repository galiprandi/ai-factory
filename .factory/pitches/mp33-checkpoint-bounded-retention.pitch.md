# Pitch: bounded checkpoint retention — end quadratic rewrites without losing recovery capability

## 1. Validated final objective

Job execution checkpoints remain durable operational-recovery state but stop growing and rewriting quadratically: per-update persistence cost stays roughly constant regardless of session length, total checkpoint size is mechanically capped, and recovery semantics (violent death leaves a complete usable checkpoint) are preserved.

## 2. Problem and evidence

Root cause journal `.factory/journal/20261228T231500Z-root-cause-teardown-ordering-deadlock.md` (Defect A): every ACP session update triggers `checkpoint_callback` → full serialization of ALL accumulated `protocol_exchanges` + `session_updates` → atomic rewrite of the entire file. Measured in job c23c54e4: 26,719 exchanges / 26,714 updates, file reaching ~37MB, rewritten thousands of times — hundreds of GB of I/O per long job (process lifetime write_bytes 532 GB). Cost is O(N²) in messages for both I/O and json serialization CPU on the event loop thread, progressively slowing the job itself; on the 8h builds the user has deemed legitimate it becomes the dominant cost. It also inflates every failure-path serialization (the minutes-long stalls originally misdiagnosed).

Key design fact: the checkpoint is operational recovery state — what recovery actually needs is stage, error/exit state, docker command, session metadata, usage accounting — not the full wire transcript. The transcript is debugging evidence, valuable but write-once-at-end material, not rewrite-per-message material.

## 3. Appetite: scope budget

Small focused runtime change: bounded retention in the checkpoint write path plus regression coverage.

## 4. High-level conceptual solution

Split concerns inside the existing checkpoint mechanism: recovery-critical fields persist per-update as today (cheap, small); the wire transcript (`protocol_exchanges`, `session_updates`, `permission_requests`) is retained in the checkpoint only as a bounded tail (e.g. last N entries) so the file size is mechanically capped, while the complete transcript is written exactly once when the job record finalizes (success or failure), where serialization cost is paid a single time. Recovery behavior unchanged: a violent death still leaves the last complete checkpoint; the final full transcript may be absent for violently interrupted jobs — acceptable because it is evidence, not recovery state.

## 5. Included scope

- `ai_factory_runtime/runtime.py` checkpoint write path: bounded transcript retention with a documented, test-covered cap.
- One-time full transcript emission into the final job record on completion/failure paths.
- Regression tests: file size stays bounded as updates accumulate; per-update write cost does not grow with session length (mechanically asserted, e.g. bounded serialized size per checkpoint write); recovery-relevant fields remain complete and correct per update.
- `validate.sh` green.

## 6. No-gos

- No loss of recovery semantics: stage/error/exit/docker-command/session-metadata/usage must remain per-update durable exactly as today.
- No change to the checkpoint schema version semantics beyond additive/bounded behavior of the transcript fields; consumers that read the checkpoint today must not break.
- No rework of the teardown or failure paths (MP-31 owns that ground; this pitch must not conflict semantically).
- No new dependencies.

## 7. Critical constraints

- The cap must be mechanically provable: checkpoint file size bounded by a constant regardless of message count.
- Final full-transcript write must happen on BOTH success and failure finalization paths (timeout included) — evidence availability must not depend on outcome.
- The bounded tail retained in checkpoints should be sufficient for live debugging (order of hundreds of messages, not single digits) — exact N is builder freedom within reason.

## 8. Builder freedoms

- Exact cap value and tail-retention policy.
- Implementation mechanism (pre-serialization truncation vs separate transcript accumulation structure).
- Test construction within existing harness style.

## 9. Explicit rejection criteria

Reject if: recovery fields lose per-update durability; checkpoint size can grow unbounded with message count; the full transcript is unavailable in finalized job records for either success or failure outcomes; existing checkpoint consumers break; validate.sh is not green.

## 10. Empirical done criteria

1. Test: simulate a session with thousands of updates → serialized checkpoint size stays under a mechanically asserted constant bound; per-write cost does not grow.
2. Test: recovery-relevant fields are complete and correct in mid-session checkpoints exactly as before.
3. Test: finalized job records (success and timeout-failure) contain the complete transcript.
4. `validate.sh` green including offline suite.

## 11. Shaper recommendation: BET

Surgical cost elimination with established root cause, on the critical path of the user's legitimate-8h-build direction. Small appetite, large payoff, zero overlap with in-flight MP-30/MP-32 work.
