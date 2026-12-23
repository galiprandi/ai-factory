# MP-20 shaping decisions — factory economics

User decisions and delegations (2026-12-23):

1. **Direction chosen**: factory economics as the next milestone, over fault injection, supervision (MP-08), and distillation pause.
2. **Dual-purpose framing (user-originated)**: the economics data is both internal engineering truth AND commercial/marketing material for talking about the factory's virtues. Critical commercial constraint: the public material is harness-agnostic — no naming the specific agent/harness in commercial framing. The factory is harness-agnostic by design; its numbers must present that way.
3. **DORA metrics as comparative vocabulary (user idea, shaper-endorsed)**: teams evaluating adoption think in DORA terms. The bus already carries most raw data (merge frequency, lead time timestamps, correction ratios). Caveat journalized: proxies must be rigorously defined and disclosed — inflated numbers contaminate both the commercial material and the engineering truth.
4. **Measurement detail delegated to shaper**: cost dimensions (ACU server-reported usage, wall-clock, human interventions) and granularity are shaper/builder design. Devin CLI exposes `/usage` and `/session-stats` with server-reported credits/ACU/tokens per session — capture mechanics in ephemeral headless jobs is the technical unknown.
5. **Delivery mode (shaper-decided under delegation)**: analysis-first. Retroactive bus-derived measurement of existing chains (MP-15 through MP-19) plus minimal forward ACU instrumentation. DORA retrodata exists now; numbers in hours not weeks.
6. **Output location: the public repo** — the experiment is open; the distilled commercial+engineering report lives in the repo, harness-agnostic.

## Addendum: ACP-native usage discovery (user question during BET review)

User asked whether ACP already standardizes session/model/token reporting. Verified against the installed SDK schema: yes — `PromptResponse.usage` (total/input/output/thought/cached tokens) and `UsageUpdate` (with native `cost` field). The runtime currently discards all of it (captures only `stop_reason`, runtime.py:366-372). Pitch updated: instrumentation is ACP-native capture, making the cost accounting harness-agnostic by construction — which strengthens the commercial framing. Empirical unknown preserved: whether the current harness populates these fields; spike-and-fallback honesty unchanged.

## Addendum 2: no-fallback principle (user decision during BET review)

User rejected fallback estimation: measurement is defined as what the ACP protocol reports. If a harness does not populate usage data, that is a harness coverage limitation reported as a finding — never substituted by server-stats scraping, token estimation, or other proxies. This aligns measurement definition with the harness-agnostic thesis: the factory measures through the standard; coverage gaps belong to the harness.
