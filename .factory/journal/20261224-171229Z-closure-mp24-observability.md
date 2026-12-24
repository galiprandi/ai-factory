# Closure: MP-24 operational observability — audit PASS

## Verdict

Independent audit PASS (`.factory/journal/20261224-171044Z-audit-mp24-operational-observability.md`) with only cosmetic non-blocking observations. The auditor independently re-ran the boundary evidence over 12 real captured sessions (byte-identical rows) and wrote his own JSON-RPC correlation over a pi-acp session — verbatim pass-through proven by adversarial verification, not trust. CLI verified live against the real broker. 496 tests green.

## What MP-24 establishes

- **The factory is visible in flight**: persistent projection + Python SDK + two-mode CLI (`live`/`range`), emergent topology derived purely from bus evidence, retention-independent history with honest beyond-retention marking.
- **ADR-001 in production**: completion facts carry verbatim ACP protocol metadata — the factory transports, consumers interpret. Protocol evolution now costs zero factory changes.
- Documented honest bound: in-flight visibility is dispatch+elapsed — fine-grained mid-job progress does not exist in the bus (would require actor emission changes; future MP candidate if ever wanted).

## Follow-ups journalized

- Cosmetic: harness_dialect_count mislabel in evidence artifact header; argparse ordering wart.
- Residual disclosed: no live v2-enriched chain has run yet — capture-layer evidence is strong, live-emission confirmation comes free with the next real chain.
- Design tension ratified: future unknown ACP update types default-forward (protocol evolution) — if a future type carries content, hygiene boundary must be revisited. Inherited from the pitch's design, openly documented.
- MP-24 construction was interrupted twice by user messages killing the session-bound builder — motivating the dogfooding-total direction (factory builds itself, container-immune builders) discussed in shaping.
