# 2026-12-28T13:05Z — Factory sync executed: MP-28 + MP-29 active in running factory

## What happened

User ordered attack on the sync gap and asked why dependency-enqueueing was not in use despite MP-28 being merged.

### The answer to the dependency question

The Reactor capability was merged but **never ran**: it is a manual host process with no supervision, and — critically — it did not even exist in the local `penguin` checkout that executes the factory. The sync gap was blocking three capabilities at once: reactor/dependency chaining, MP-29 conflict correction loop, and all future merged work. Dependency enqueueing was impossible not because the capability is missing but because merged factory code does not activate itself. This is exactly the gap MP-30 provisioner is designed to close structurally.

### Sync execution (operator improvement session, sanctioned by user)

- Divergence: 45 local commits vs 5 remote. Local-only non-journal divergences were the documented scaffolds: actor catalog timeout/pids, runtime.py docker `--init`, Dockerfile chromium, AGENTS.md routing.
- `git merge origin/main` — **clean, zero conflicts**. Scaffolds and upstream touched disjoint files.
- Post-merge validation: `./validate.sh` green — **591 tests pass including offline no-network evidence**. Scaffolds verified preserved (builder timeout 7200, pids 1024, runtime init present).
- Dispatcher restarted with merged code (factory was idle — natural window, see below). Startup validated. MP-28 and MP-29 code now active in the running factory.
- Local-only state: merge commit `9a9ed8d` on `penguin` branch, never pushed (git policy).

### Timing: chrome MP gatekeeper escalation created the window

The chrome MP v1 intake (189bd8ce) was escalated-terminal by the gatekeeper with an **uncertain** verdict — not a rejection. The gatekeeper produced exemplary structured uncertainty feedback:

1. **Contradiction** (shaping defect, mine): done criterion #2 still required a visible "new-game entry" during active play while scope/directives/no-gos/rejection criteria all forbade it — stale text from before the user's decision refinement.
2. **Contradiction**: rejection criterion rejected "any difficulty indicator" while passive text was explicitly permitted.
3. **Ambiguity**: inline-endgame rejection was unscoped while win surface explicitly allows inline treatment.
4. **Repo mismatch** (crucial mechanical intelligence): validate.sh mechanically requires specific ids/hooks/primitives (`new-game-button`, `difficulty-picker` with all four options, named functions, no `.style.` manipulation, service-worker network-first primitives). Wholesale deletion would turn validation red against the pitch's own green requirement. Guidance: keep required markup hidden/re-purposed into endgame surfaces OR extend validate.sh in the same change.

### Resolution path

All corrections applied to the pitch document (commit). v1 abandoned via resolution (event 4631e173), sharpened v2 resubmitted at offset 282 with causal link to the abandoned submission. The gatekeeper uncertainty loop worked exactly as designed: ambiguity returned to shaping, correction, renewed submission — no builder compute wasted on contradictory boundaries.

### Operator tooling frictions discovered

- `event_cli.py publish --data` expects a **file path**, not inline JSON — first silent failure.
- `human_intervention.resolved.v1` schema accepts only `resolution` + `chosen_option` (no rationale/decided_by fields) — validation correctly rejected extra fields.
- `intake.submitted.v1` requires `title`, `work_text`, `target_repository`, `base_branch`.
- `--correlation-id` and `--causation-id` must always be supplied together.

### Dependency enqueueing: what is now possible

With MP-28 active, the reactor exists as runnable code (`scripts/events/reactor_cli.py`, `ai_factory_runtime/reactor.py`) but still has no custodian — running it remains a manual operator act until MP-30 provisions it. Next improvement session candidate: run the reactor as a supervised scaffold (same watcher pattern as dispatcher) so MPs can be enqueued with dependencies immediately rather than waiting for MP-30.
