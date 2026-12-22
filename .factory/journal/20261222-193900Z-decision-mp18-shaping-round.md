# Decisions: MP-18 shaping round (user delegation + answers)

1. **Experiment target: sustained autonomous operation on the sudoku** — shaper-decided under user delegation. The MP-16/17 machinery is newborn and has never run in regime; self-modification over unproven sustained operation doubles the blast surface. Self-modification deferred to MP-19+.
2. **The two pending corrections fold into MP-18** (user choice): adapter check-consumption re-implementation over the workflow-runs API, and the F3 dedup/terminality robustness defects.
3. **No explicit cost cap** — mechanical limits (bounded correction budgets, serial jobs) are sufficient constraint.
