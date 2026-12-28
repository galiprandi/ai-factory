# 2026-12-28T15:12Z — Reactor activated as supervised scaffold: dependency enqueueing now real

## What happened

User approved running the MP-28 Reactor as a supervised scaffold rather than waiting for MP-30. Replicated the dispatcher custody pattern exactly:

- Watcher script `.factory/reactor-state/stress-mobile/watch-reactor.sh` (pid file `/tmp/ai-factory-reactor.pid`, 10s supervision loop)
- systemd user unit `ai-factory-reactor-watch.service` — enabled, persistent custody, survives reboots
- Reactor running against production topic `ai-factory.events.v1`, group `ai-factory-reactor-stress-mobile`
- Verified: `startup-validated` + `reactor-started` logged; `status` command returns live bus-derived projection (empty registrations, as expected)

## Operational doctrine going forward

**All new MPs are registered through the reactor (`reactor_cli.py register`), not direct intake publish.** Reasons:

1. Reactor-registered work becomes dependency-addressable: future MPs can declare dependencies on its registration UUID.
2. Release publishes the intake submission with correct causation (work_released → intake.submitted) — factory truth preserved.
3. Registrations published after a dependency's terminal merge are born satisfied — no ordering race.

## Current queue implication

MP-30 cannot depend on the chrome MP via the reactor because the chrome MP was direct-intake submitted before the reactor existed — there is no registration UUID to reference. MP-30 will be timed manually when the chrome MP merges. From modular-architecture onward, true dependency chaining applies: modular-architecture depends on chrome outcome, stale features chain after, all registered once their predecessors exist as registrations.

## Singleton discipline

Exactly one reactor instance per topic (scan-then-publish is not atomic across processes). The watcher pattern enforces this by pidfile custody; never run a second manual instance against `ai-factory.events.v1`.
