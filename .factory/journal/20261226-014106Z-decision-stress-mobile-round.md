# Decision: sustained-operation stress round — 10 mobile features enqueued

## Context

User directed the first sustained production-style stress test: design 10 features for mobile medium-to-expert sudoku players (with full shaper autonomy after researching best-in-class sudoku apps), enqueue all at once, monitor how the factory drains the queue. Research inputs: Andoku 3, Brainium, Sudoku.com, AI Factory Sudoku feature sets.

## Round design decisions

1. **10 pitches written** (`.factory/pitches/stress-mobile/`): ordered by dependency — generator first (foundation), difficulty flow second, then independent features ordered by mobile-criticality. Each is a tight single-feature work item with pre-made product decisions (no product-invention burden on builders), explicit scope limits, and acceptance criteria.
2. **All enqueued at once** — the bus is the queue; the dispatcher drains serially by design (synchronous poll loop, verified in dispatcher.py:426). This is the purest stress of sustained operation.
3. **Intervention policy — hands-off**: chain-level failures belong to the machinery (correction cycles, escalations); shaper intervenes only in factory-infrastructure failures. Gatekeeper uncertainty escalations answered by shaper-as-operator, each resolution journalized.
4. **What this exercises for the first time**: sustained multi-chain operation, same-repo sequential construction under moving main, correction cycles under load, gatekeeper judgment variance across varied inputs, deploy pipeline under repeated merges, accumulated cost accounting, dispatcher memory/scan behavior over hours.
5. Target repo constraints noted: factory gh token lacks workflow scope — pitches deliberately avoid CI/workflow changes.
6. MP-27 closed before this round (audit PASS): every merge auto-deploys to https://galiprandi.github.io/sudoku/ behind the validation gate — the game will evolve live feature by feature.

## Evidence

User direction 2026-12-26: full autonomy for feature design after market research, enqueue all together, monitor the factory.
