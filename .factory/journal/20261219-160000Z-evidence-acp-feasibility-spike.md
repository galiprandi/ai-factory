---
type: evidence
created_at: 2026-12-19T16:00:00Z
author: shaper
tags: [mp12, mp13, acp, feasibility, spike]
related: []
supersedes: null
---

# Evidence: ACP feasibility spike — real harness driven programmatically

## Entry

Shaping spike for MP-12/13, run in `/tmp` (outside repo, no repo mutation):

- Official ACP Python SDK (`agent-client-protocol` package) installed cleanly on Python 3.14.4 (SDK supports 3.10-3.15).
- `spawn_agent_process(SimpleClient(), "devin", "acp")` — the Devin CLI's `acp` stdio server mode — completed the initialize handshake (`protocol_version=1`, full agent capabilities advertised) and created a session successfully.
- Both candidate harnesses expose ACP server mode: `devin acp` and `opencode acp` (v2.5.1).
- Docker is present and running on the host.

## Implications

The validated ACP preference is feasible end to end at the protocol level. Remaining harness-specific risks (credentials inside containers, permission modes, image construction) belong to MP-14 where the real Builder actor is shaped.

## Shaper decisions within user delegation (MP-12/13 round)

1. MP-12 and MP-13 shaped as ONE combined pitch — their evidence is inseparable.
2. Test actor: echo fixture agent over the real ACP wire protocol (implemented with the official SDK) for deterministic mechanics, running in ephemeral Docker containers. The real-harness proof is this spike plus MP-14's genuine scope; no real-harness container in this pitch.
