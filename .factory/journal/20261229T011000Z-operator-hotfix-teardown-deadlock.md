# 2026-12-29T01:10Z — Operator hotfix: teardown deadlock (documented factory-unblock exception)

## What happened

Fourth victim of the teardown-ordering deadlock: chrome MP builder attempt 2 timed out at 00:55Z (26,886 updates in 2h — heavily working, but the workload does not fit 7200s at free-tier latency; 2/2 attempts timed out). Dispatcher wedged identically: `acp-session-incomplete` final stage, 83.7% CPU, ep_poll, zero bus events.

## Why the operator hotfix exception applies

The factory-native-remediation rule forbids manual fixes except documented local hotfixes to unblock the factory itself. The condition is met here in its purest form: **the factory cannot reliably fix the deadlock because the deadlock kills the factory while it tries**. Every job that exceeds its timeout — including MP-31's own builder — wedges the dispatcher indefinitely, turning the self-repair into a coin flip that costs hours per loss. Additionally the chrome MP is empirically unbuildable-in-7200s under current free-tier latency, so the deadlock was guaranteed to keep firing.

## The hotfix (local penguin only, NOT in main)

In `ai_factory_runtime/runtime.py`, timeout path: kill the client process immediately when the timeout fires, before the transport context exit begins. Process death closes the pipes, the receive loop sees EOF, `conn.close()` completes, and the bounded outer teardown unwinds as designed. Success paths untouched. This is the minimal correct ordering inversion; MP-31 remains the proper factory-native fix (regression tests, bounded waits everywhere, merge to main), after which the sync absorbs it and the hotfix becomes redundant upstream.

## Verification

- Syntax/import verified.
- Wedged dispatcher killed 01:08Z; watcher restarted it in ~10s with the patched runtime; startup-validated; chrome job attempt 3 launched 01:08:39Z.
- Critical pending verification: the first post-hotfix timeout must complete the failure path in seconds (checkpoint reaches `acp-transport-teardown-returned` and failure outcome publishes). If chrome attempt 3 times out, that becomes the live validation of the hotfix.

## Strategic implications registered

- MP-31 is now doubly critical: it is both the proper fix and permanently exposed to the defect it fixes until it merges.
- Chrome MP queue position blocks MP-31; each failed chrome attempt costs a 2h cycle. Post-hotfix the cost is compute-only (factory survives), but abandonment at the first escalation point should be evaluated to prioritize MP-31.
