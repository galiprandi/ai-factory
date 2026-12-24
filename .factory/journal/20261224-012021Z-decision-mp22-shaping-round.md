# MP-22 shaping decisions — harness swap validation

User decisions (2026-12-24):

1. **Direction**: harness swap — prove the harness-agnostic thesis with evidence.
2. **Validation, not migration**: validate once per harness that it works inside the lifecycle and reports consumption correctly — opencode, agy, pi-acp — then return to devin as the operational workhorse because swe-2-1-* models have no quota limits.
3. **Terminal validation first** (user requirement): verify licenses/credit before betting. Results: opencode (deepseek provider configured) responds, agy responds, pi responds — all auth functional. pi-acp adapter exists on npm (v0.0.36) but is not yet installed.

## Shaper notes

- The harness swap requires new containerized actor images per harness (opencode/agy/pi-acp packaging) plus LLM-provider key injection per harness — same accepted boundary as devin (consumption-only risk).
- Validation focus: the builder role is the demanding one; audit/merge remain devin during validation chains unless evidence suggests otherwise.
