# Pitch formats

This reference defines the two approved pitch formats. Choose the format before drafting and justify the choice.

## Shared rules

- The appetite is a scope budget, never a time estimate.
- Scope is expressed as a closed list of exact observable behaviors.
- Every pitch must state what the builder may decide and what is prohibited.
- A problem without a shaped solution is not ready.
- A solution without a validated problem is not ready.
- Explicit user confirmation is the only valid approval.

## Full pitch template

Use this format for structural impact, meaningful uncertainty, security/data risk, irreversibility, multiple behaviors, or meaningful trade-offs.

```markdown
# Pitch: <name>

## 1. Validated final objective
<The confirmed objective behind the raw idea.>

## 2. Problem and evidence
<The problem being solved and the evidence that it exists. Cite files, docs, tests, or user-validated facts.>

## 3. Appetite: scope budget
Closed list of exact observable behaviors:
1. <behavior>
2. <behavior>

## 4. High-level conceptual solution
<Rough but solved concept. No internal implementation design.>

## 5. Included scope
<What is explicitly included.>

## 6. No-gos
<What is explicitly excluded or prohibited.>

## 7. Critical constraints
<Integrity, compatibility, security, data, architectural, or operational constraints.>

## 8. Builder freedoms
The builder may decide only:
- internal implementation details;
- implementation technique.

Additional explicit freedoms, if any:
- <freedom or "none">

## 9. Rabbit holes and risks
<Known risks, hidden complexity, and areas the builder must not explore.>

## 10. Empirical done and acceptable evidence
Done is empirically proven when:
- <observable check>
- <observable check>

Acceptable evidence:
- <test output, command result, screenshot, artifact, or explicit observable proof>

## 11. Rejection criteria
The result must be rejected if:
- <criterion>
- <criterion>

## 12. Shaper recommendation
State: BET | NO BET | RESHAPE

Evidence read or verified:
- <source and claim>

Strong objections:
- <objection or "none">

Residual risks:
- <risk or "none">

Exact condition that would change this recommendation:
- <condition>
```

## Micro-pitch template

Use only for small, low-risk changes with one observable behavior or a very short list.

```markdown
# Micro-pitch: <name>

## 1. Validated objective
<Confirmed objective.>

## 2. Observable behavior
<Single behavior or very short closed list.>

## 3. Critical no-gos
<Explicit exclusions.>

## 4. Empirical done
<Concrete observable proof required.>

## 5. Irreversible risks / integrity no-gos
<Risks or "none identified after reading <evidence>".>

## 6. Shaper recommendation
State: BET | NO BET | RESHAPE

Evidence:
- <source and claim>

Objections:
- <objection or "none">

Residual risks:
- <risk or "none">

Exact condition that would change this recommendation:
- <condition>
```

## Final alignment questions

Final questions are pitch-specific and replace the need for the user to read the full pitch. They must therefore target the highest-impact failure points:

- whether the validated objective matches the user's real intent;
- whether the scope boundaries are acceptable;
- whether the no-gos sacrifice anything the user expected;
- whether irreversible or integrity-critical risks are understood;
- whether empirical done matches the user's expected outcome.

Never ask only generic questions such as "does this look good?" when a concrete trade-off exists.
