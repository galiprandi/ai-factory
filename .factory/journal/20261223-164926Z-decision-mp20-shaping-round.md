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

## Addendum 3: pre-BET harness coverage spike (user-directed)

User directed empirical probing of ACP usage reporting across harnesses before betting. Probe method: trivial prompt over raw ACP (spawn_agent_process, initialize/new_session/prompt), inspecting PromptResponse.usage and session updates. Results (2026-12-23):

- **devin cli (`devin acp --model swe-2-1-medium`)**: usage POPULATED (total/input/output tokens); UsageUpdate notifications carry context-window used/size; `cost` field NOT populated (None) — cost conversion requires tokens x model pricing. Vendor metadata in field_meta (input/output tokens, subagent context).
- **opencode (`opencode acp`, v2.5.1)**: usage POPULATED and richer (adds thought/cached token breakdown); cost POPULATED natively — `Cost(amount=..., currency='USD')` computed by the harness itself.

Conclusion: ACP-native measurement is viable; coverage variance across harnesses is real and is itself reportable data per the no-fallback principle. Auggie not probed (not installed, requires Augment account). DeepSeek is a model provider not a harness — it would run inside a harness whose reporting applies. Probe script at /tmp/acp-probe/probe.py (ephemeral, not committed).

## Addendum 4: cost-field hypothesis falsified (user-hypothesized, tested)

User hypothesized devin's empty cost field might be an artifact of the free model tier (swe-2-1-medium is Free per `devin models`). Tested with swe-2-1-medium-priority (paid: $0.5/1M input, $2.5/1M output): cost field STILL None. Conclusion: devin cli does not populate the ACP cost field regardless of model pricing tier — a harness coverage finding. Nuance: cost remains computable without violating no-fallback, because token counts ARE ACP-reported data and model pricing is public (`devin models` output) — conversion is arithmetic over standard-reported data with disclosed pricing source, not estimation substituting for missing standard data.

## Addendum 5: deep harness exploration — actor visibility (user-directed)

User redirected the exploration: not just cost — visibility INTO what happens inside each actor. Deep probe of all locally available ACP harnesses with a tool-use-forcing prompt (file creation), auto-approved permissions, full update stream capture. Probe artifacts: /tmp/acp-probe/results/*.json (ephemeral).

### Coverage matrix (probe date 2026-12-23)

| harness | tokens | cost | thought chunks | tool calls w/ detail | modes/config | auth status |
|---|---|---|---|---|---|---|
| devin cli (swe-2-1-medium) | YES incl. cached | NO (None always, any tier) | YES | YES (title, kind, embedded content) | YES richest (config_option_update, current_mode_update) | works |
| opencode v2.5.1 | YES fullest (thought+cached) | YES native USD | YES detailed reasoning | YES (name, kind, raw input) | basic | works |
| agy | YES fullest incl. cached write | NO | YES verbose reasoning | YES (name, locations w/ paths) | basic | works |
| auggie | — | — | — | — | — | BLOCKED: requires `auggie auth login` (no account configured) |

### Update types observed across harnesses

agent_message_chunk, agent_thought_chunk, tool_call (start), tool_call_update (progress/completion), usage_update, session_info_update, available_commands_update, config_option_update, current_mode_update, permission_request. This is a full behavioral stream: reasoning text, every tool invocation with parameters/locations, outcomes, token consumption — the complete inside-the-actor picture.

### Key facts for the factory

1. The factory runtime ALREADY captures the raw stream: `client.session_updates` and `permission_requests` land in the job record (runtime.py:448-449) — but nothing consumes/distills them. Visibility exists in raw form; there is no extraction, no accounting, no behavioral summary.
2. Token accounting is uniform across all probeable harnesses — the economics measurement is harness-agnostic in practice, not just theory.
3. Cost is opencode-only; per-harness coverage variance is confirmed data.
4. Vendor metadata differs (devin uses cognition.ai/* field_meta keys) — distillation must treat field_meta as vendor-specific enrichment, core schema as the portable layer.

## Addendum 6: scope decision (user)

MP-20 remains economics as pitched (tokens/cost/timing/DORA with disclosed proxies). Behavioral actor visibility (thought streams, tool-call distillation, inside-the-actor observability) is deferred to MP-21 as its own milestone. Incremental MPs, each small.
