# Operational pause: free-tier daily rate limit exhausted — factory paused until reset

At ~22:32Z all builder jobs started failing within ~60s of launch: `RateLimitError: free-models-per-day-high-balance` — the OpenRouter free-tier daily allowance is exhausted (litellm fallback chain also failed). Continuing to run would burn retry budgets (3 per chain) on guaranteed failures and generate escalation noise requiring operator cleanup.

Operator decision: paused the factory (dispatcher watcher stopped, dispatcher process terminated) until the OpenRouter free-tier daily reset (~midnight UTC). No useful work was possible before then in any case; pausing preserves retry budgets. Restart scheduled ~00:05Z.

Notable evidence while failing: the zombie stress-era triggering events (a8e688d1, 9bb363ae, 82842b76, 313e5ed6 — the exact ids whose interventions were resolved as abandoned hours earlier) were REDISPATCHED and burned retry attempts before the pause. Live confirmation of the MP-35 reconciliation-truthfulness defect family: abandonment resolutions do not prevent redispatch in the current machinery.

Bright spot in the same window: MP-35 gatekeeper passed buildable — all four queued MPs (32/33/34/35) are approved for build. Queue for the restart: MP-30 correction cycle 2 → MP-32 → MP-33 → MP-34 → MP-35 builders.

This incident is also fresh evidence for the registered rate-limit pacing/capacity backlog item: the factory needs graceful degradation when the daily allowance dies — ideally pausing itself rather than burning budgets.
