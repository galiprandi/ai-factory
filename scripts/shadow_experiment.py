#!/usr/bin/env python3
"""MP-23 shadow experiment: would behavioral facts have changed real decisions?

Shadow-only analysis.  Computes pre-declared deterministic signals from the
distilled behavioral facts and compares them against the decisions the factory
actually took (audit verdicts, merge outcomes) as recorded in operator-local
sidecar artifacts.  Changes nothing.  Null results are valid findings.

Signal definitions are fixed in this file BEFORE any inspection of outcomes;
no per-chain post-rationalization.

Usage: python3 scripts/shadow_experiment.py [--corpus .factory/evidence/mp23]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

ROOTS = [
    ".factory/evidence/mp1213",
    ".factory/evidence/mp14",
    ".factory/evidence/mp15",
    ".factory/evidence/mp1617",
    ".factory/dispatcher-state/mp18/job-logs",
    ".factory/evidence/mp19",
    ".factory/dispatcher-state/mp19/job-logs",
    ".factory/dispatcher-state/mp20/job-logs",
    ".factory/evidence/mp21-corrections",
    ".factory/dispatcher-state/mp22/job-logs",
]

# ---------------------------------------------------------------------------
# Pre-declared shadow signals (fixed definitions, deterministic)
# ---------------------------------------------------------------------------
#
# SQ1 (audit rigor): an audit PASS verdict is "behaviorally supported" if the
#   auditor job shows diff_read_observed OR validation_exec_observed.
#   Shadow disagreement = a real PASS verdict with neither signal present.
#
# SQ2 (looping/anomaly): a builder job is "anomalous" if
#   repeated_tool_signature_max_run >= 3 OR error_rate >= 0.2 (with >=3 tool
#   calls).  Shadow expectation: anomalous-builder chains should correlate
#   with troubled outcomes (no merge / multiple attempts).
#
# SQ3 (builder self-validation): a builder "self-validated" if
#   validation_exec_observed in the builder job.  Shadow question: do chains
#   whose builder self-validated pass audit on the first attempt more often?


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def scan_actual_decisions() -> dict[str, dict]:
    """Recover actual factory decisions per chain from sidecar artifacts."""

    decisions: dict[str, dict] = {}
    for relative in ROOTS:
        root = REPO_ROOT / relative
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.json")):
            if path.name.endswith(".audit.json"):
                try:
                    sidecar = json.loads(path.read_text())
                except Exception:
                    continue
                body = sidecar.get("audit") if isinstance(sidecar, dict) else None
                if not isinstance(body, dict):
                    continue
                pitch = body.get("pitch_event_id")
                verdict = body.get("verdict")
                if isinstance(pitch, str) and isinstance(verdict, str):
                    slot = decisions.setdefault(pitch, {"chain_id": pitch, "audit_verdicts": [], "merges": []})
                    slot["audit_verdicts"].append({"verdict": verdict, "job_id": sidecar.get("job_id")})
            elif path.name.endswith(".merger.json"):
                try:
                    sidecar = json.loads(path.read_text())
                except Exception:
                    continue
                body = sidecar.get("merger") if isinstance(sidecar, dict) else None
                if not isinstance(body, dict):
                    continue
                pitch = body.get("pitch_event_id")
                if isinstance(pitch, str):
                    slot = decisions.setdefault(pitch, {"chain_id": pitch, "audit_verdicts": [], "merges": []})
                    slot["merges"].append(
                        {"merge_commit": body.get("merge_commit"), "job_id": sidecar.get("job_id")}
                    )
    return decisions


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default=str(REPO_ROOT / ".factory/evidence/mp23"))
    args = parser.parse_args()
    corpus = Path(args.corpus)

    facts = load_jsonl(corpus / "behavioral-facts.jsonl")
    chains_doc = json.loads((corpus / "behavioral-chains.json").read_text())
    chains = chains_doc["chains"]
    facts_by_job = {f["job_id"]: f for f in facts}
    decisions = scan_actual_decisions()

    rows = []
    for chain in chains:
        chain_id = chain["chain_id"]
        builder_jobs = [j for j in chain["jobs"] if j["role"] == "builder"]
        auditor_jobs = [j for j in chain["jobs"] if j["role"] == "auditor"]
        merger_jobs = [j for j in chain["jobs"] if j["role"] == "merger"]
        decision = decisions.get(chain_id)

        actual_verdicts = decision["audit_verdicts"] if decision else []
        actual_merges = decision["merges"] if decision else []
        merged = bool(merger_jobs) or bool(actual_merges)
        first_verdict = actual_verdicts[0]["verdict"] if actual_verdicts else None
        attempts = len(builder_jobs)

        # SQ1
        sq1 = None
        if auditor_jobs and first_verdict:
            auditor_fact = facts_by_job.get(auditor_jobs[0]["job_id"], {})
            verification = auditor_fact.get("verification", {})
            supported = bool(
                verification.get("diff_read_observed") or verification.get("validation_exec_observed")
            )
            sq1 = {
                "verdict": first_verdict,
                "behaviorally_supported": supported,
                "shadow_agrees": supported or first_verdict != "pass",
                "detail": "pass verdict with verification signals present"
                if supported and first_verdict == "pass"
                else ("pass verdict WITHOUT behavioral verification evidence" if not supported and first_verdict == "pass" else "non-pass verdict"),
            }

        # SQ2
        sq2 = None
        if builder_jobs:
            anomalies = []
            for job in builder_jobs:
                fact = facts_by_job.get(job["job_id"], {})
                iteration = fact.get("iteration", {})
                errors = fact.get("errors", {})
                anomalous = iteration.get("repeated_tool_signature_max_run", 0) >= 3 or (
                    (errors.get("error_rate") or 0) >= 0.2 and iteration.get("tool_call_count", 0) >= 3
                )
                anomalies.append(
                    {
                        "job_id": job["job_id"],
                        "anomalous": anomalous,
                        "max_run": iteration.get("repeated_tool_signature_max_run"),
                        "error_rate": errors.get("error_rate"),
                    }
                )
            any_anomalous = any(a["anomalous"] for a in anomalies)
            troubled = (not merged) or attempts > 1 or first_verdict not in (None, "pass")
            sq2 = {
                "builder_anomalous": any_anomalous,
                "chain_troubled": troubled,
                "merged": merged,
                "builder_attempts_observed": attempts,
                "shadow_agrees": any_anomalous == troubled,
                "per_builder": anomalies,
            }

        # SQ3
        sq3 = None
        if builder_jobs and first_verdict:
            self_validated = any(
                facts_by_job.get(j["job_id"], {}).get("verification", {}).get("validation_exec_observed")
                for j in builder_jobs
            )
            sq3 = {
                "builder_self_validated": self_validated,
                "first_audit_verdict": first_verdict,
            }

        rows.append(
            {
                "chain_id": chain_id,
                "origin_jobs": sorted({j.get("origin") for j in chain["jobs"] if j.get("origin")}),
                "harnesses": sorted({j.get("harness") for j in chain["jobs"] if j.get("harness")}),
                "job_count": chain["job_count"],
                "merged": merged,
                "first_audit_verdict": first_verdict,
                "decision_evidence": "recorded" if decision else "absent",
                "sq1_audit_rigor": sq1,
                "sq2_anomaly": sq2,
                "sq3_self_validation": sq3,
            }
        )

    # Aggregate shadow verdicts
    def _rate(rows, key, field):
        eligible = [r for r in rows if r.get(key)]
        if not eligible:
            return {"eligible": 0}
        agree = sum(1 for r in eligible if r[key].get(field))
        return {"eligible": len(eligible), "agree": agree, "disagree": len(eligible) - agree}

    sq1_summary = _rate(rows, "sq1_audit_rigor", "shadow_agrees")
    sq2_summary = _rate(rows, "sq2_anomaly", "shadow_agrees")

    # SQ3 aggregate: first-pass rate split by self-validation
    sq3_rows = [r for r in rows if r.get("sq3_self_validation")]
    with_sv = [r for r in sq3_rows if r["sq3_self_validation"]["builder_self_validated"]]
    without_sv = [r for r in sq3_rows if not r["sq3_self_validation"]["builder_self_validated"]]
    sq3_summary = {
        "eligible": len(sq3_rows),
        "self_validated_count": len(with_sv),
        "self_validated_first_pass_rate": round(
            sum(1 for r in with_sv if r["sq3_self_validation"]["first_audit_verdict"] == "pass") / len(with_sv), 4
        )
        if with_sv
        else None,
        "non_self_validated_count": len(without_sv),
        "non_self_validated_first_pass_rate": round(
            sum(1 for r in without_sv if r["sq3_self_validation"]["first_audit_verdict"] == "pass") / len(without_sv), 4
        )
        if without_sv
        else None,
    }

    result = {
        "schema_version": 1,
        "mode": "shadow-only; no decision changed",
        "signal_definitions": {
            "SQ1": "audit pass is behaviorally supported iff auditor diff_read_observed OR validation_exec_observed",
            "SQ2": "builder anomalous iff repeated_tool_signature_max_run>=3 OR error_rate>=0.2 with >=3 tool calls; troubled iff not merged OR >1 attempt OR first verdict non-pass",
            "SQ3": "builder self-validated iff validation_exec_observed in builder job; compare first-pass rates",
        },
        "summaries": {"sq1": sq1_summary, "sq2": sq2_summary, "sq3": sq3_summary},
        "per_chain": rows,
    }

    out = corpus / "shadow-experiment.json"
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"chains": len(rows), "sq1": sq1_summary, "sq2": sq2_summary, "sq3": sq3_summary}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
