# Decisions: MP-16/17 shaping round (user answers)

1. **Validators come from target-repo convention** — the repository declares its own validation; the factory executes it sandboxed. Generic, scales to any repo.
2. **Validator failure feeds the same correction loop** as semantic audit rejects — mechanical output is highly actionable feedback; shared bounded correction budget.
3. Shaper-decided within delegation: MP-16 and MP-17 shaped as ONE combined pitch — their evidence is inseparable (validation pass only matters because the merger consumes it). Validators are deterministic container execution (no LLM). Two new event types are required and justified: validation facts and merge facts — the first contract additions since MP-12/13's intervention types. Merge strategy: squash-equivalent single strategy documented in pitch.
