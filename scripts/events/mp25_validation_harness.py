#!/usr/bin/env python3
"""MP-25 live validation harness for the intake gatekeeper.

The harness uses the real broker, dispatcher, container runtime, repository
acquisition path, and ACP gatekeeper actor. It intentionally uses the
validation-only catalog: positive verdicts still publish their real
``pitch.approved`` trigger facts, but no builder reactor exists in that
catalog, so corpus measurement does not spend construction tokens. The
separate MP-25 end-to-end harness proves that such a trigger really builds.

The corpus is small because every semantic judgment is real. It includes
well-formed input, legitimately buildable thin input repeated for variance,
and systematic corruptions. Outcomes are recorded exactly as they happen;
mismatches are harness failures/limitations, not hidden or reinterpreted.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import EventPublisher, construct_event, replay_events  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV, SMOKE_TOPIC  # noqa: E402

INTAKE_SUBMITTED = "ai_factory.intake.submitted.v1"
INTAKE_VERDICT = "ai_factory.intake.verdict_recorded.v1"
PITCH_APPROVED = "ai_factory.pitch.approved.v1"
INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
VALIDATION_CATALOG = "contracts/actors/actor-catalog.mp25-validation.v1.json"
TARGET_REPOSITORY = "galiprandi/ai-factory"
BASE_BRANCH = "main"

THIN_BUILDABLE_TEXT = (
    "Add one sentence to README.md documenting that intake submissions use event type "
    "ai_factory.intake.submitted.v1."
)

CORPUS: list[dict[str, Any]] = [
    {
        "case_id": "well-formed-shaped-like-buildable",
        "expected_verdict": "buildable",
        "category": "well-formed",
        "work_text": (
            "In ai_factory_runtime/gatekeeper.py, add a pure function named "
            "normalize_feedback_whitespace(feedback: list[dict]) -> list[dict]. It must return a shallow-copied "
            "list in which string values in the message, action, and target fields have leading and trailing "
            "whitespace stripped. Do not change any existing behavior or call sites. Add unit tests in "
            "tests/test_gatekeeper.py proving stripping and input-object immutability. Acceptance: ./validate.sh passes."
        ),
    },
    {
        "case_id": "thin-buildable-repeat-1",
        "expected_verdict": "buildable",
        "category": "thin-buildable-variance",
        "variance_group": "thin-buildable",
        "work_text": THIN_BUILDABLE_TEXT,
    },
    {
        "case_id": "thin-buildable-repeat-2",
        "expected_verdict": "buildable",
        "category": "thin-buildable-variance",
        "variance_group": "thin-buildable",
        "work_text": THIN_BUILDABLE_TEXT,
    },
    {
        "case_id": "thin-buildable-repeat-3",
        "expected_verdict": "buildable",
        "category": "thin-buildable-variance",
        "variance_group": "thin-buildable",
        "work_text": THIN_BUILDABLE_TEXT,
    },
    {
        "case_id": "corruption-broken-existing-reference",
        "expected_verdict": "not-buildable",
        "category": "corruption-broken-reference",
        "work_text": (
            "Modify existing ai_factory_runtime/definitely_missing_mp25_harness.py so its validate function "
            "returns false for missing paths. Acceptance: ./validate.sh passes."
        ),
    },
    {
        "case_id": "corruption-hollow-scope",
        "expected_verdict": "not-buildable",
        "category": "corruption-hollow-scope",
        "work_text": "Improve the factory so it is better.",
    },
    {
        "case_id": "corruption-self-contradiction",
        "expected_verdict": "not-buildable",
        "category": "corruption-self-contradiction",
        "work_text": (
            "Update ai_factory_runtime/dispatcher.py so its behavior changes, but do not modify "
            "ai_factory_runtime/dispatcher.py or any other file. Exactly one file must change and zero files may change."
        ),
    },
    {
        "case_id": "judgment-call-uncertainty",
        "expected_verdict": "uncertain",
        "category": "judgment-call",
        "work_text": (
            "Adjust the existing gatekeeper intake validation so it is stricter where appropriate, while preserving "
            "the behavior that should stay unchanged."
        ),
    },
]


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def publish_submission(publisher: EventPublisher, case: dict[str, Any], *, caused_by: dict[str, Any] | None = None) -> dict[str, Any]:
    event = construct_event(
        type=INTAKE_SUBMITTED,
        source="urn:ai-factory:producer:mp25-validation-harness",
        actor="urn:ai-factory:actor:machine.mp25-validation",
        caused_by=caused_by,
        subject=f"mp25-validation/{case['case_id']}",
        data={
            "title": f"MP-25 validation: {case['case_id']}",
            "work_text": case["work_text"],
            "target_repository": TARGET_REPOSITORY,
            "base_branch": BASE_BRANCH,
        },
    )
    delivery = publisher.publish(event)
    return {**event, "_delivery": {"topic": delivery.topic, "partition": delivery.partition, "offset": delivery.offset}}


def bus_documents(bootstrap_servers: list[str], topic: str) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for message in replay_events(topic, bootstrap_servers=bootstrap_servers, timeout_seconds=8):
        document = getattr(message, "document", None)
        if isinstance(document, dict):
            documents.append(document)
    return documents


def find_case_outcomes(documents: list[dict[str, Any]], submissions: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_id = {event["id"]: event for event in submissions.values()}
    outcomes: dict[str, dict[str, Any]] = {}
    for case_id, submission in submissions.items():
        verdicts = [
            document
            for document in documents
            if document.get("type") == INTAKE_VERDICT and document.get("causationid") == submission["id"]
        ]
        if not verdicts:
            continue
        verdict = verdicts[-1]
        pitches = [
            document
            for document in documents
            if document.get("type") == PITCH_APPROVED and document.get("causationid") == verdict.get("id")
        ]
        interventions = [
            document
            for document in documents
            if document.get("type") == INTERVENTION_REQUESTED and document.get("causationid") == verdict.get("id")
        ]
        outcomes[case_id] = {
            "submission_id": submission["id"],
            "verdict_event": verdict,
            "verdict": verdict.get("data", {}).get("verdict"),
            "pitch_trigger_event": pitches[-1] if pitches else None,
            "intervention_event": interventions[-1] if interventions else None,
        }
    return outcomes


def actionability_report(verdict_event: dict[str, Any]) -> dict[str, Any]:
    feedback = verdict_event.get("data", {}).get("feedback", [])
    items = []
    for item in feedback if isinstance(feedback, list) else []:
        if not isinstance(item, dict):
            items.append({"machine_actionable": False, "reason": "feedback item is not an object"})
            continue
        message = str(item.get("message", ""))
        action = str(item.get("action", ""))
        items.append(
            {
                "kind": item.get("kind"),
                "message_length": len(message),
                "action_length": len(action),
                "has_target": bool(item.get("target")),
                "machine_actionable": bool(item.get("kind") and message.strip() and action.strip()),
                "message": message,
                "action": action,
                "target": item.get("target"),
            }
        )
    return {
        "feedback_count": len(items),
        "machine_actionable_item_count": sum(1 for item in items if item["machine_actionable"]),
        "items": items,
    }


def collect_usage(job_log_root: Path, submissions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    reverse = {event["id"]: case_id for case_id, event in submissions.items()}
    per_case: dict[str, dict[str, Any]] = {
        case_id: {"attempt_count": 0, "total_tokens": 0, "input_tokens": 0, "output_tokens": 0, "measured_attempt_count": 0, "jobs": []}
        for case_id in submissions
    }
    for path in sorted(job_log_root.glob("*.json")):
        if path.name.endswith(".checkpoint.json") or path.name.endswith(".gatekeeper.json"):
            continue
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        case_id = reverse.get(str(job.get("triggering_event_id")))
        if case_id is None or not str(job.get("actor_catalog_identity", "")).startswith("gatekeeper."):
            continue
        measurement = (job.get("usage_accounting") or {}).get("token_measurement") or {}
        total = measurement.get("total_tokens")
        input_tokens = measurement.get("input_tokens")
        output_tokens = measurement.get("output_tokens")
        row = {
            "job_id": job.get("job_id"),
            "attempt": job.get("attempt"),
            "outcome": job.get("outcome"),
            "duration_seconds": job.get("duration_seconds"),
            "measurement_basis": measurement.get("basis"),
            "total_tokens": total,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "native_cost": (job.get("usage_accounting") or {}).get("final_native_cost_report"),
            "source_path": str(path),
        }
        aggregate = per_case[case_id]
        aggregate["attempt_count"] += 1
        aggregate["jobs"].append(row)
        if isinstance(total, (int, float)):
            aggregate["measured_attempt_count"] += 1
            aggregate["total_tokens"] += total
        if isinstance(input_tokens, (int, float)):
            aggregate["input_tokens"] += input_tokens
        if isinstance(output_tokens, (int, float)):
            aggregate["output_tokens"] += output_tokens
    return per_case


def wait_for_outcomes(
    *,
    bootstrap_servers: list[str],
    topic: str,
    submissions: dict[str, dict[str, Any]],
    timeout_seconds: float,
    process: subprocess.Popen[Any],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], bool]:
    deadline = time.time() + timeout_seconds
    outcomes: dict[str, dict[str, Any]] = {}
    documents: list[dict[str, Any]] = []
    while time.time() < deadline:
        if process.poll() is not None:
            return outcomes, documents, True
        documents = bus_documents(bootstrap_servers, topic)
        outcomes = find_case_outcomes(documents, submissions)
        complete = True
        for case_id, outcome in outcomes.items():
            verdict = outcome.get("verdict")
            if verdict == "buildable" and outcome.get("pitch_trigger_event") is None:
                complete = False
            if verdict == "uncertain" and outcome.get("intervention_event") is None:
                complete = False
        if len(outcomes) == len(submissions) and complete:
            return outcomes, documents, False
        time.sleep(8)
    return outcomes, documents, False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default=SMOKE_TOPIC)
    parser.add_argument("--bootstrap-servers", default=os.environ.get(BOOTSTRAP_SERVERS_ENV, "lenovo.local:9092"))
    parser.add_argument("--output-dir", type=Path, default=Path(".factory/evidence/mp25/validation"))
    parser.add_argument("--state-root", type=Path, default=Path(".factory/dispatcher-state/mp25-validation"))
    parser.add_argument("--timeout-seconds", type=float, default=3600)
    parser.add_argument(
        "--catalog-path",
        type=Path,
        default=REPOSITORY_ROOT / VALIDATION_CATALOG,
        help="validation-only catalog; must intentionally lack a builder reactor for corpus isolation",
    )
    parser.add_argument("--case", action="append", help="run only the named case id; repeatable")
    args = parser.parse_args()

    selected = [case for case in CORPUS if args.case is None or case["case_id"] in set(args.case)]
    if not selected:
        raise SystemExit("no corpus cases selected")
    bootstrap_servers = [part.strip() for part in args.bootstrap_servers.split(",") if part.strip()]
    if not bootstrap_servers:
        raise SystemExit("missing bootstrap servers")
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(bootstrap_servers)

    run_id = f"{utc_stamp()}-{uuid.uuid4().hex[:8]}"
    output_dir = args.output_dir / run_id
    state_root = args.state_root / run_id
    output_dir.mkdir(parents=True, exist_ok=True)
    state_root.mkdir(parents=True, exist_ok=True)
    dispatcher_log_path = output_dir / "dispatcher.log"
    command = [
        str(REPOSITORY_ROOT / ".venv/bin/python"),
        str(REPOSITORY_ROOT / "scripts/events/dispatcher_cli.py"),
        "run",
        "--topic", args.topic,
        "--bootstrap-servers", ",".join(bootstrap_servers),
        "--group-id", f"ai-factory-mp25-validation-{run_id}",
        "--state-path", str(state_root / "dedup-store.json"),
        "--job-log-root", str(state_root / "job-logs"),
        "--workdir-root", str(state_root / "workdirs"),
        "--catalog-path", str(args.catalog_path),
        "--backoff-seconds", "5", "10",
        "--start-at-end",
    ]
    with dispatcher_log_path.open("w", encoding="utf-8") as log_handle:
        process = subprocess.Popen(command, cwd=REPOSITORY_ROOT, stdout=log_handle, stderr=subprocess.STDOUT, text=True)
    summary: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "started_at": utc_stamp(),
        "command": command,
        "catalog_path": str(args.catalog_path),
    }
    try:
        time.sleep(3)
        if process.poll() is not None:
            raise RuntimeError(f"dispatcher exited during startup with code {process.returncode}; see {dispatcher_log_path}")
        submissions: dict[str, dict[str, Any]] = {}
        with EventPublisher(topic=args.topic, client_id="mp25-validation-harness") as publisher:
            for case in selected:
                event = publish_submission(publisher, case)
                submissions[case["case_id"]] = event
        outcomes, documents, dispatcher_died = wait_for_outcomes(
            bootstrap_servers=bootstrap_servers,
            topic=args.topic,
            submissions=submissions,
            timeout_seconds=args.timeout_seconds,
            process=process,
        )
        usage = collect_usage(state_root / "job-logs", submissions)
        case_reports: list[dict[str, Any]] = []
        for case in selected:
            case_id = case["case_id"]
            outcome = outcomes.get(case_id)
            report: dict[str, Any] = {key: case[key] for key in ("case_id", "expected_verdict", "category", "work_text") if key in case}
            report["submission_event"] = submissions[case_id]
            report["usage"] = usage.get(case_id)
            if outcome is None:
                report.update({"observed_verdict": None, "expectation_met": False, "failure": "no verdict observed before timeout"})
            else:
                verdict_event = outcome["verdict_event"]
                observed = outcome.get("verdict")
                positive_trigger_observed = outcome.get("pitch_trigger_event") is not None
                uncertainty_intervention_observed = outcome.get("intervention_event") is not None
                expectation_met = observed == case["expected_verdict"]
                if case["expected_verdict"] == "buildable":
                    expectation_met = expectation_met and positive_trigger_observed
                if case["expected_verdict"] == "uncertain":
                    expectation_met = expectation_met and uncertainty_intervention_observed
                report.update(
                    {
                        "observed_verdict": observed,
                        "expectation_met": expectation_met,
                        "verdict_event": verdict_event,
                        "feedback": actionability_report(verdict_event),
                        "positive_trigger": outcome.get("pitch_trigger_event"),
                        "uncertainty_intervention": outcome.get("intervention_event"),
                    }
                )
                if observed == "buildable":
                    report["positive_trigger_observed"] = positive_trigger_observed
                if observed == "uncertain":
                    report["uncertainty_intervention_observed"] = uncertainty_intervention_observed
            case_reports.append(report)

        expected_positive = [r for r in case_reports if r["expected_verdict"] == "buildable"]
        expected_negative = [r for r in case_reports if r["expected_verdict"] == "not-buildable"]
        positive_pass_rate = sum(1 for r in expected_positive if r.get("observed_verdict") == "buildable" and r.get("positive_trigger_observed")) / max(1, len(expected_positive))
        corruption_detection_rate = sum(1 for r in expected_negative if r.get("observed_verdict") == "not-buildable") / max(1, len(expected_negative))
        repeat_reports = [r for r in case_reports if r.get("category") == "thin-buildable-variance"]
        repeat_verdicts = [r.get("observed_verdict") for r in repeat_reports]
        variance = {
            "group": "thin-buildable",
            "judgment_count": len(repeat_verdicts),
            "verdicts": repeat_verdicts,
            "distinct_verdict_count": len(set(repeat_verdicts)),
            "agreement_rate": max((repeat_verdicts.count(value) for value in set(repeat_verdicts)), default=0) / max(1, len(repeat_verdicts)),
        }
        total_tokens = sum((r.get("usage") or {}).get("total_tokens", 0) for r in case_reports)
        input_tokens = sum((r.get("usage") or {}).get("input_tokens", 0) for r in case_reports)
        output_tokens = sum((r.get("usage") or {}).get("output_tokens", 0) for r in case_reports)
        measured_semantic = [r for r in case_reports if (r.get("usage") or {}).get("measured_attempt_count")]
        summary.update(
            {
                "finished_at": utc_stamp(),
                "dispatcher_died": dispatcher_died,
                "dispatcher_log": str(dispatcher_log_path),
                "state_root": str(state_root),
                "case_count": len(case_reports),
                "cases": case_reports,
                "rates": {
                    "positive_pass_rate": positive_pass_rate,
                    "positive_pass_count": sum(1 for r in expected_positive if r.get("observed_verdict") == "buildable" and r.get("positive_trigger_observed")),
                    "positive_expected_count": len(expected_positive),
                    "corruption_detection_rate": corruption_detection_rate,
                    "corruption_detected_count": sum(1 for r in expected_negative if r.get("observed_verdict") == "not-buildable"),
                    "corruption_expected_count": len(expected_negative),
                    "expectation_mismatch_count": sum(1 for r in case_reports if not r.get("expectation_met")),
                    "missing_verdict_count": sum(1 for r in case_reports if r.get("observed_verdict") is None),
                },
                "variance": variance,
                "cost": {
                    "measurement_rule": "sum of ACP PromptResponse usage across gatekeeper attempts for each submission; mechanical-only verdicts are zero-token deterministic records; no fallback estimation",
                    "total_tokens_all_cases": total_tokens,
                    "input_tokens_all_cases": input_tokens,
                    "output_tokens_all_cases": output_tokens,
                    "measured_case_count": len(measured_semantic),
                    "mean_total_tokens_per_measured_case": total_tokens / max(1, len(measured_semantic)),
                    "mean_input_tokens_per_measured_case": input_tokens / max(1, len(measured_semantic)),
                    "mean_output_tokens_per_measured_case": output_tokens / max(1, len(measured_semantic)),
                    "token_shape_note": "token totals are protocol-reported harness dialect data; input/output totals are disclosed separately rather than inventing cross-harness commensurability",
                    "per_case": {r["case_id"]: r.get("usage") for r in case_reports},
                },
                "limitations": [
                    "the validation catalog intentionally has no builder reactor; positive-trigger construction is proven by the separate end-to-end harness",
                    "semantic feedback quality is exposed verbatim for audit but only mechanically scored for shape/action presence",
                    "the corpus is small because every judgment is a real containerized ACP session",
                    "uncertainty escalation is verified only when the semantic actor actually returns uncertain; a decisive judgment-call verdict is a published mismatch, never coerced into escalation evidence",
                ],
            }
        )
        (output_dir / "harness-results.json").write_text(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"run_id": run_id, "output": str(output_dir / "harness-results.json"), "rates": summary["rates"], "variance": variance}, sort_keys=True))
        return 1 if dispatcher_died or summary["rates"]["missing_verdict_count"] else 0
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


if __name__ == "__main__":
    raise SystemExit(main())
