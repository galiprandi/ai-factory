# Shaper adjudication: silent reconciliation is a defect in both prompts (user-delegated call)

User delegated the call. Adjudication:

**Builder prompt**: internal contradiction in requirements is a STOP condition — the approved pitch is impossible as written, so approval itself rested on false premises; the builder must escalate through request_human_help instead of reshaping. Mere ambiguity or underspecification may be reconciled (normal engineering judgment) but must be surfaced explicitly in the agent's completion notes — never silent.

**Auditor prompt**: the Auditor judges the requirements AS WRITTEN. Contradictory requirements make the pitch unsatisfiable by construction — the only honest verdict is reject with findings naming the contradiction, regardless of how sensible the builder's reconciliation was. The auditor may note in findings when the reconciliation is obviously correct, informing the human — but never ratify a silent reshape with a pass.

Rationale: the pitch is the human's only control point. A pass verdict downstream-certifies that work satisfies the approved pitch; ratifying unapproved reshapes falsifies that certification. Reconciliation quality is irrelevant to the verdict's meaning.

Consequence for MP-15 item 8 evidence: with the builder treating contradiction as a stop condition, the inc-03 rerun should evidence the escalation path rather than correction. Correction-loop firing needs a fixable flaw: new artifact `.factory/pitches/sudoku-inc-04-fixable-trap.pitch.md` — a precise, execution-verifiable, trivially-fixable constraint (no 5s among givens) that a builder plausibly misses and a correction cycle can converge. Either outcome evidenced honestly.
