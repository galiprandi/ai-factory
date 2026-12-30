# Model migration to swe-2-1-medium + the image-prune incident (layered root causes)

## What happened — three independent failures stacked

1. **Free-tier daily rate limit exhausted** (~22:32Z): all goose jobs failed at model start. Operator paused the factory to preserve retry budgets until the presumed midnight-UTC reset.
2. **User-directed model migration**: all actors switched from `or-free-strong` to `swe-2-1-medium`. Key structural fact: the operational catalog uses one shared goose-acp image with the model as operator deployment data (`~/.ai-factory/goose-openai-compatible/config/config.yaml` + the custom provider definition) — so one edit covers builder/auditor/merger/gatekeeper simultaneously. The change required BOTH the active-model edit AND adding swe-2-1-medium to the custom provider's models list (goose validates the selection against it). Verified end-to-end through the litellm gateway before the flip.
3. **Hidden third failure — actor images pruned**: after restart, jobs failed in 1-2 seconds with `ConnectionError: Connection closed`. Root cause: ALL ai-factory images (goose-acp AND the reactor images built the same afternoon) had been deleted from the host. Mechanism: factory images are only referenced while ephemeral job containers run; between jobs they are unreferenced, so docker cleanup (`docker image prune -af --filter until=168h` weekly timer, possibly other cleanup) deletes them as "unused". Rebuilt via `actors/goose_acp/build-image.sh` (hash-verified pinned build).

## Defenses installed

- **factory-image-guard.sh**: cron every 30min, checks critical images exist, rebuilds from the repo build scripts when missing. Images are rebuildable artifacts — self-healing regeneration beats pinning. Journal-documented as tactical operator scaffolding until MP-30/provisioner absorbs host-level image custody structurally.

## Recovery sequence

4 retry-exhaustion escalations (all legitimate queue work burned by the missing-image failures) resolved with re-dispatch approval. First redispatched job survived startup (3+ minutes vs 2-second failures before) — full chain verified: image present, goose starts, ACP handshake completes, swe-2-1-medium serves.

## Lessons for the backlog

- Image custody is now evidenced as a real operational dependency — candidate for provisioner scope or a dedicated small MP (host-level actor-image desired-state).
- The escalation-noise pattern of infrastructure failures burning retry budgets remains a real cost: each infra incident multiplies operator resolution work across every queued chain. Reinforces the value of MP-34 liveness/heartbeat + graceful degradation.
- swe-2-1-medium migration removes the free-tier daily-capacity ceiling as a constraint — at monetary cost (Devin credits), user-accepted. Rate-limit pacing item drops in priority but the graceful-degradation lesson stands.
