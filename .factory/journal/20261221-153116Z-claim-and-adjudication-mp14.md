# Claim + Shaper adjudication: MP-14 implementation complete

## Claim (not acceptance)

Builder reports MP-14 complete: 359 tests green, positive end-to-end evidence with real agent-built PR #2 on galiprandi/sudoku, negative evidence (3 non-delivery jobs → zero completion facts → exactly one escalation), credential scans clean. Full report at `.factory/evidence/mp14/BUILDER-REPORT.md`. Pending independent audit.

## Shaper adjudication: broker reachability ambiguity

The pitch's rejection criterion "the bus or broker is reachable from inside the container" literally conflicts with the approved unrestricted egress (a no-auth dev broker on the LAN is TCP-reachable from anything with free network access). Adjudication of intent:

- The criterion means: **no factory-provided bus access path inside the container** — no broker configuration, credentials, SDK, environment variables, or mediated write channel beyond the single approved MCP tool. That intent is satisfied.
- Raw TCP reachability of the no-auth development broker is an inseparable consequence of the accepted unrestricted egress posture, not a factory-provided access path. It is journalized here as a **residual laboratory risk**: an agent could in principle discover and write to the broker; mitigation belongs to a future hardening pitch (network policy or broker authentication), not to MP-14.

This adjudication binds the MP-14 audit.

## Bonus validated

The mediated channel proved itself in real operation: a run-1 agent escalated a workdir permission problem through `request_human_help`, producing real bus event `1a5d13cf-...` — exactly the channel behaving as designed.
