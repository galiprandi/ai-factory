# Power-loss event: real-world fault injection (unplanned) and resilience round opening

## The event

2026-12-23 ~17:24 UTC: power outage; the Lenovo host lost power mid-construction. The MP-20 builder subagent died with ~10 minutes of uncommitted work (usage capture module, economics tooling, tests, exp04 pitch artifact). Machine rebooted 21:22 local. User directed: leverage this as a real extreme-case resilience test — better than induced fault injection because it is unplanned and total.

## Forensic capture (before any recovery action)

Captured to /tmp/powerloss-forensics (ephemeral): git status, full uncommitted diff, dispatcher-state inventory, container/process inventory, file timestamps, boot records. Key facts: no factory machinery was mid-chain at death (dispatcher/ingestion were not running — MP-20 was still in construction, not operation); the death was at the operator/construction layer, not the machinery layer. No orphaned job containers found after reboot.

## What this exposed — two distinct resilience layers

1. **Construction/operator layer (what actually died)**: builder WIP existed only in the working tree — survival was luck (filesystem persisted), not design. Process rule below.
2. **Factory machinery layer (not exercised this time)**: power loss MID-CHAIN — in-flight job containers orphaned, dispatcher death between event consumption and job completion — remains untested in regime. MP-18 correction B made dedup survive restarts, but mid-job power-loss semantics (orphaned containers, partial deliveries, push-without-fact windows) have never been exercised. This is the deep resilience question.

## Process rule effective immediately: checkpoint discipline

Builders must commit work-in-progress early and often — checkpoint commits at meaningful sub-milestones, never more than ~30 minutes of uncommitted work. WIP commits are labeled as such and may be incomplete; custody of unfinished work beats polished loss. This rule applied retroactively to the current event: the shaper committed the builder's exact uncommitted state as a labeled power-loss checkpoint (commit 6d1e703) before any continuation.

## Sequencing decision (shaper, user direction noted)

MP-20 completes first (mid-flight, checkpoint recoverable). Crash resilience of factory machinery becomes the next shaped milestone (displacing or merging with MP-21 behavioral visibility — shaping decision pending user input when we get there). The power-loss recovery narrative of MP-20 itself is evidence input for that round.
