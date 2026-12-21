# Decisions: MP-14 shaping round (user answers)

1. **Harness: Devin CLI** inside the Builder container, auth moved from the local machine so it starts logged in; model swe-2-1-medium. (OpenCode/OpenRouter discarded for v1.)
2. **Fact emission posture**: the deterministic runtime must NOT be ambitious. It emits `implementation.completed` when mechanical delivery is verified (changes exist and were delivered) — nothing semantic. Whether the work is finished/correct is the Auditor actor's job, never the runtime's.
3. **Mediated MCP channel over ACP** (user's architectural intent for choosing ACP): the actor gets tools through the protocol, mediated/validated host-side — never raw broker access. v1 scope delegated to shaper with minimalist mandate: exactly one tool, `request_human_help`.
4. **Network egress: unrestricted in v1** — documented accepted laboratory risk (the credential boundary is already closed; remaining risk is consumption/exfiltration of low-value secrets). Hardening may be a future pitch.
