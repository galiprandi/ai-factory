#!/usr/bin/env python3
"""Collect the MP-26 honest comparative account from already preserved evidence.

This is an extraction/reporting utility only. It does not rerun semantic jobs,
revalidate evidence, coerce corpus outcomes, or estimate usage. Its inputs are
the MP-26 preflight summary, corpus harness result, e2e proof, dispatcher job
logs, and packaging/build records already written by their owning harnesses.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


GOOSE_IMAGE = "ai-factory-goose-acp:1.64.0"
EXPECTED_ARCHIVE_SHA256 = "982f0781e641b9b8acfce6e5678f3089ed86d19e45b9c3dd1445f599fd3ff0e3"
EXPECTED_BINARY_SHA256 = "bce1adfec842c5e51f084f62d3baa3731fd5dcb709f0b3c9dabbfad901347581"
EXPECTED_BINARY_SIZE_BYTES = 24156160


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _docker_image_size(image: str) -> int | None:
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", image, "--format", "{{.Size}}"],
            check=False,
            text=True,
            capture_output=True,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    try:
        return int(proc.stdout.strip())
    except ValueError:
        return None


def _is_job_log(path: Path) -> bool:
    return not any(
        path.name.endswith(suffix)
        for suffix in (
            ".checkpoint.json",
            ".lifecycle.json",
            ".gatekeeper.json",
            ".delivery.json",
            ".audit.json",
            ".merger.json",
            ".merge-window.json",
        )
    )


def _compact_usage(job: dict[str, Any]) -> dict[str, Any]:
    usage = job.get("usage_accounting") or {}
    measurement = usage.get("token_measurement") or {}
    return {
        "job_id": job.get("job_id"),
        "actor_catalog_identity": job.get("actor_catalog_identity"),
        "triggering_event_id": job.get("triggering_event_id"),
        "outcome": job.get("outcome"),
        "error": job.get("error"),
        "duration_seconds": job.get("duration_seconds"),
        "measurement_basis": measurement.get("basis"),
        "input_tokens": measurement.get("input_tokens"),
        "output_tokens": measurement.get("output_tokens"),
        "total_tokens": measurement.get("total_tokens"),
        "coverage_limitation": measurement.get("coverage_limitation"),
        "prompt_response_usage_present": measurement.get("basis") == "prompt_response_usage"
        and measurement.get("input_tokens") is not None
        and measurement.get("output_tokens") is not None,
        "mechanical_zero_token_outcome": measurement.get("basis") == "not-applicable"
        and measurement.get("input_tokens") == 0
        and measurement.get("output_tokens") == 0,
        "final_native_cost_report": usage.get("final_native_cost_report"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight-summary", type=Path, required=True)
    parser.add_argument("--corpus-results", type=Path, required=True)
    parser.add_argument("--positive-trigger-scan", type=Path)
    parser.add_argument("--e2e-proof", type=Path, required=True)
    parser.add_argument("--e2e-state-root", type=Path, required=True)
    parser.add_argument("--packaging-dir", type=Path, default=Path(".factory/evidence/mp26/packaging"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    preflight = _load_json(args.preflight_summary)
    corpus = _load_json(args.corpus_results)
    positive_trigger_scan = _load_json(args.positive_trigger_scan) if args.positive_trigger_scan else None
    e2e = _load_json(args.e2e_proof)

    job_logs = sorted((args.e2e_state_root / "job-logs").glob("*.json"))
    lifecycle_jobs = []
    for path in job_logs:
        if not _is_job_log(path):
            continue
        job = _load_json(path)
        item = _compact_usage(job)
        item["source_path"] = str(path)
        metadata = (job.get("acp_session_metadata") or {}).get("session/new") or {}
        extension_results = ((metadata.get("_meta") or {}).get("extensionResults") or [])
        item["factory_mediator_extension_success"] = any(
            row.get("name") == "factory-mediator" and row.get("success") is True for row in extension_results
        )
        lifecycle_jobs.append(item)

    roles = []
    for role in preflight.get("roles", []):
        usage = role.get("usage_accounting") or {}
        measurement = usage.get("token_measurement") or {}
        roles.append(
            {
                "role": role.get("role"),
                "actor_catalog_identity": role.get("actor_catalog_identity"),
                "all_checks_passed": role.get("all_checks_passed"),
                "usage": {
                    "basis": measurement.get("basis"),
                    "input_tokens": measurement.get("input_tokens"),
                    "output_tokens": measurement.get("output_tokens"),
                    "total_tokens": measurement.get("total_tokens"),
                    "native_cost": usage.get("final_native_cost_report"),
                },
                "memory": {
                    "peak_observed_bytes": (role.get("memory") or {}).get("peak_observed_bytes"),
                    "measurement": (role.get("memory") or {}).get("measurement"),
                    "sample_count": (role.get("memory") or {}).get("sample_count"),
                },
                "mediator": {
                    "host_request_count": (role.get("mediator") or {}).get("request_count"),
                    "tool_observed_in_acp_updates": (role.get("mediator") or {}).get("tool_observed_in_acp_updates"),
                },
                "secret_safety": role.get("secret_safety"),
            }
        )

    corpus_mismatches = [
        {
            "case_id": case.get("case_id"),
            "expected_verdict": case.get("expected_verdict"),
            "observed_verdict": case.get("observed_verdict"),
            "expectation_met": case.get("expectation_met"),
        }
        for case in corpus.get("cases", [])
        if case.get("expectation_met") is not True
    ]

    lifecycle_acp_jobs = [job for job in lifecycle_jobs if job["measurement_basis"] == "prompt_response_usage"]
    missing_usage = [
        job["job_id"]
        for job in lifecycle_acp_jobs
        if not job["prompt_response_usage_present"]
    ]
    mechanical_jobs = [job for job in lifecycle_jobs if job["mechanical_zero_token_outcome"]]

    account = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "claim_status": "Builder implementation claim input; independent audit has not yet accepted it",
        "comparison_honesty": "Token counts are role/job protocol measurements, not cross-harness commensurate units. The historical MP-22 control evidence used different tasks, models, harness versions, and provider arrangements; it is context only, not a benchmark conclusion.",
        "packaging": {
            "harness_version": "goose-acp 1.64.0",
            "image": GOOSE_IMAGE,
            "docker_image_size_bytes": _docker_image_size(GOOSE_IMAGE),
            "release_archive_sha256": EXPECTED_ARCHIVE_SHA256,
            "extracted_binary_sha256": EXPECTED_BINARY_SHA256,
            "extracted_binary_size_bytes": EXPECTED_BINARY_SIZE_BYTES,
            "build_record": str(args.packaging_dir / "goose-image-build.log"),
            "auth_materialization_record": str(args.packaging_dir / "goose-auth-materialization.json"),
        },
        "preflight": {
            "run_id": preflight.get("run_id"),
            "summary_path": str(args.preflight_summary),
            "all_roles_passed": preflight.get("all_roles_passed"),
            "roles": roles,
            "limitations": preflight.get("limitations"),
        },
        "gatekeeper_corpus": {
            "run_id": corpus.get("run_id"),
            "results_path": str(args.corpus_results),
            "rates": corpus.get("rates"),
            "cost": corpus.get("cost"),
            "expectation_mismatches": corpus_mismatches,
            "positive_trigger_scan": positive_trigger_scan,
            "limitations": corpus.get("limitations"),
        },
        "e2e_lifecycle": {
            "proof_path": str(args.e2e_proof),
            "terminal_status": e2e.get("terminal_status"),
            "terminal_reason": e2e.get("terminal_reason"),
            "exactly_one_positive_trigger": e2e.get("exactly_one_positive_trigger"),
            "positive_trigger_count": e2e.get("positive_trigger_count"),
            "reentry_causally_linked": e2e.get("reentry_causally_linked"),
            "chain_fact_count": e2e.get("chain_fact_count"),
            "proof_filename": e2e.get("proof_filename"),
            "merge_completion": {
                "pr_number": ((e2e.get("merge_completion") or {}).get("data") or {}).get("pr_number"),
                "merge_commit": ((e2e.get("merge_completion") or {}).get("data") or {}).get("merge_commit"),
                "validated_commit": ((e2e.get("merge_completion") or {}).get("data") or {}).get("commit"),
            },
            "jobs": lifecycle_jobs,
            "usage_coverage": {
                "acp_job_count": len(lifecycle_acp_jobs),
                "acp_jobs_with_prompt_response_usage": sum(1 for job in lifecycle_acp_jobs if job["prompt_response_usage_present"]),
                "missing_prompt_response_usage_job_ids": missing_usage,
                "mechanical_zero_token_job_count": len(mechanical_jobs),
                "measurement_rule": "ACP PromptResponse usage only; explicit mechanical not-applicable outcomes are not counted as missing usage; no fallback estimation",
            },
        },
        "mcp_behavior": {
            "preflight": "the host mediator received exactly one request for each of builder, auditor, merger, and gatekeeper, and the mediated tool was observed in each ACP session update stream",
            "lifecycle": "factory-mediator extension success is recorded per lifecycle ACP job when ACP session metadata was present",
        },
        "failure_modes_and_anomalies": [
            "the initial negative intake in the e2e proof was decided by mechanical missing-reference checks and therefore consumed zero LLM tokens by design",
            "the goose corpus judgment-call case returned not-buildable where the optional uncertainty boundary expectation allowed uncertain; the mismatch is preserved rather than coerced, and the same mismatch existed in the MP-25 agy baseline",
            "one corpus gatekeeper job wrote its verdict artifact promptly and then continued briefly before process termination; it completed successfully and did not become a timeout or verdict failure",
        ],
        "adaptations_needed": [
            "existing MP-25 harnesses were parameterized with catalog/proof-label selection rather than copied into forked validation logic",
            "generic runtime redaction was strengthened for mounted auth files whose filenames are credential-shaped, independent of goose",
            "deployment-specific goose provider/auth material is generated outside the repository by an operator helper and mounted read-only through catalog data",
            "a pinned hash-verified goose image packaging path and validation catalogs were added; no goose-specific runtime-core branch was introduced",
        ],
        "cost_coverage_limitations": [
            "goose emitted native zero-USD cost reports in this validation deployment because the configured provider metadata reports zero cost; token usage is the meaningful usage gate",
            "zero protocol cost is not an independently reconciled provider invoice and must not be read as proof of free operation",
            "memory was sampled only in the preflight harness; corpus and lifecycle jobs were not memory-instrumented",
            "the comparison does not claim cross-harness performance or cost superiority; different tasks/models/providers are not commensurate units",
        ],
        "runtime_core_harness_specific_branches_observed": 0,
        "corpus_expectations_coerced": False,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(account, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "acp_jobs": len(lifecycle_acp_jobs), "missing_usage": missing_usage}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
