# Decisions: MP-19 shaping round (user answers)

1. **The factory repository goes public** — user chose open experiment. Hygiene scan verified: no real credentials anywhere (only test fixtures/redacted forms), no sensitive infrastructure data beyond the benign mDNS hostname. Repo to be created as galiprandi/ai-factory public with initial push — the push is explicitly authorized by this decision.
2. **Work: small real improvements** from journalized residuals — honest evidence with bounded risk, not trivial exercise, not the progress supervisor.
3. Shaper-decided within delegation: the factory repo gains its own repo-owned validation (validate.sh running the unittest suite + GitHub Actions workflow) as bootstrap, honoring the validation-ownership decision on itself — the factory dogfoods its own contract.
