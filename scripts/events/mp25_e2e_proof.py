#!/usr/bin/env python3
"""MP-25 live end-to-end proof: negative bounce -> causally linked re-entry -> positive build chain.

This harness uses the real broker, dispatcher, containerized gatekeeper,
builder, auditor, merger, GitHub adapter, and target repository. It runs on
``ai-factory.smoke.v1`` and selects the MP-25 agy validation catalog so
builder/gatekeeper inference is cheap where the cataloged harness allows it;
auditor and merger remain the operational devin actors. Nothing is simulated:
the negative verdict must be a bus fact, the re-entry submission is caused by
that verdict, the positive verdict must emit exactly one pitch.approved fact,
and the pre-existing builder chain must actually execute from that fact.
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
IMPLEMENTATION_TYPES = {"ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2"}
AUDIT_TYPES = {"ai_factory.audit.completed.v1", "ai_factory.audit.completed.v2"}
MERGE_TYPES = {"ai_factory.merge.completed.v1", "ai_factory.merge.completed.v2"}
E2E_CATALOG = "contracts/actors/actor-catalog.mp25-e2e-agy.v1.json"
TARGET_REPOSITORY = "galiprandi/sudoku"
BASE_BRANCH = "main"


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def bus_documents(bootstrap_servers: list[str], topic: str) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for message in replay_events(topic, bootstrap_servers=bootstrap_servers, timeout_seconds=8):
        document = getattr(message, "document", None)
        if isinstance(document, dict):
            documents.append(document)
    return documents


def publish_submission(
    publisher: EventPublisher,
    *,
    title: str,
    work_text: str,
    subject: str,
    caused_by: dict[str, Any] | None = None,
) -> dict[str, Any]:
    event = construct_event(
        type=INTAKE_SUBMITTED,
        source="urn:ai-factory:producer:mp25-e2e-proof",
        actor="urn:ai-factory:actor:machine.mp25-e2e-proof",
        caused_by=caused_by,
        subject=subject,
        data={
            "title": title,
            "work_text": work_text,
            "target_repository": TARGET_REPOSITORY,
            "base_branch": BASE_BRANCH,
        },
    )
    delivery = publisher.publish(event)
    return {**event, "_delivery": {"topic": delivery.topic, "partition": delivery.partition, "offset": delivery.offset}}


def caused_by(documents: list[dict[str, Any]], event_id: str, types: set[str] | None = None) -> list[dict[str, Any]]:
    return [
        document
        for document in documents
        if document.get("causationid") == event_id and (types is None or document.get("type") in types)
    ]


def first_caused(documents: list[dict[str, Any]], event_id: str, types: set[str] | None = None) -> dict[str, Any] | None:
    matches = caused_by(documents, event_id, types)
    return matches[-1] if matches else None


def chain_snapshot(correlation_id: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [document for document in documents if document.get("correlationid") == correlation_id]


def collect_gatekeeper_usage(job_log_root: Path, submission_ids: set[str]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for path in sorted(job_log_root.glob("*.json")):
        if path.name.endswith(".checkpoint.json") or path.name.endswith(".gatekeeper.json"):
            continue
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(job.get("triggering_event_id")) not in submission_ids or not str(job.get("actor_catalog_identity", "")).startswith("gatekeeper."):
            continue
        measurement = (job.get("usage_accounting") or {}).get("token_measurement") or {}
        rows.append(
            {
                "triggering_event_id": job.get("triggering_event_id"),
                "job_id": job.get("job_id"),
                "attempt": job.get("attempt"),
                "outcome": job.get("outcome"),
                "duration_seconds": job.get("duration_seconds"),
                "measurement_basis": measurement.get("basis"),
                "total_tokens": measurement.get("total_tokens"),
                "input_tokens": measurement.get("input_tokens"),
                "output_tokens": measurement.get("output_tokens"),
                "native_cost": (job.get("usage_accounting") or {}).get("final_native_cost_report"),
                "source_path": str(path),
            }
        )
    measured = [row for row in rows if isinstance(row.get("total_tokens"), (int, float))]
    return {
        "measurement_rule": "ACP PromptResponse usage only, summed per gatekeeper attempt; zero-token mechanical verdicts are explicit; no fallback estimation",
        "jobs": rows,
        "measured_attempt_count": len(measured),
        "total_tokens": sum(row["total_tokens"] for row in measured),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default=SMOKE_TOPIC)
    parser.add_argument("--bootstrap-servers", default=os.environ.get(BOOTSTRAP_SERVERS_ENV, "lenovo.local:9092"))
    parser.add_argument("--output-dir", type=Path, default=Path(".factory/evidence/mp25/e2e"))
    parser.add_argument("--state-root", type=Path, default=Path(".factory/dispatcher-state/mp25-e2e"))
    parser.add_argument("--timeout-seconds", type=float, default=7200)
    parser.add_argument(
        "--catalog-path",
        type=Path,
        default=REPOSITORY_ROOT / E2E_CATALOG,
        help="full lifecycle validation catalog containing gatekeeper, builder, auditor, and merger reactors",
    )
    parser.add_argument(
        "--proof-label",
        default="mp25",
        help="short ASCII label used in the trivial proof artifact filename and operator-visible titles",
    )
    args = parser.parse_args()

    bootstrap_servers = [part.strip() for part in args.bootstrap_servers.split(",") if part.strip()]
    if not bootstrap_servers:
        raise SystemExit("missing bootstrap servers")
    proof_label = args.proof_label.strip().lower()
    if not proof_label or not proof_label.isascii() or not all(character.isalnum() or character in "-_" for character in proof_label):
        raise SystemExit("proof label must be non-empty ASCII alphanumeric plus '-' or '_'")
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(bootstrap_servers)
    run_id = f"{utc_stamp()}-{uuid.uuid4().hex[:8]}"
    compact = run_id.replace("-", "").replace("Z", "z")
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
        "--group-id", f"ai-factory-mp25-e2e-{run_id}",
        "--state-path", str(state_root / "dedup-store.json"),
        "--job-log-root", str(state_root / "job-logs"),
        "--workdir-root", str(state_root / "workdirs"),
        "--catalog-path", str(args.catalog_path),
        "--backoff-seconds", "10", "30",
        "--start-at-end",
    ]
    with dispatcher_log_path.open("w", encoding="utf-8") as log_handle:
        process = subprocess.Popen(command, cwd=REPOSITORY_ROOT, stdout=log_handle, stderr=subprocess.STDOUT, text=True)
    result: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "started_at": utc_stamp(),
        "command": command,
        "catalog_path": str(args.catalog_path),
        "proof_label": proof_label,
    }
    try:
        time.sleep(3)
        if process.poll() is not None:
            raise RuntimeError(f"dispatcher exited during startup with code {process.returncode}; see {dispatcher_log_path}")

        missing_path = f"src/definitely_missing_mp25_{uuid.uuid4().hex[:10]}.py"
        broken_text = (
            f"Modify existing {missing_path} so its validate function returns false for missing paths. "
            "Acceptance: repository validation passes."
        )
        proof_filename = f"{proof_label}_intake_proof_{compact.lower()}.md"
        corrected_text = (
            f"Create {proof_filename} at the repository root. The file must contain exactly these two lines, "
            "in this order, with a final newline:\n"
            f"# {proof_label.upper()} intake proof\nrun_id: {run_id}\n"
            "Do not modify any other file. Acceptance: the file exists with exactly that content."
        )
        with EventPublisher(topic=args.topic, client_id="mp25-e2e-proof") as publisher:
            broken = publish_submission(
                publisher,
                title=f"{proof_label.upper()} negative bounce proof {run_id}",
                work_text=broken_text,
                subject=f"{proof_label}-e2e-negative/{run_id}",
            )
        correlation_id = broken["correlationid"]
        result["initial_submission"] = broken
        deadline = time.time() + args.timeout_seconds
        reentry = None
        terminal_status = "timeout"
        terminal_reason = "timeout waiting for terminal chain evidence"
        documents: list[dict[str, Any]] = []
        positive_verdict = None
        positive_pitch = None
        negative_verdict = None

        while time.time() < deadline:
            if process.poll() is not None:
                terminal_status = "dispatcher-died"
                terminal_reason = f"dispatcher exited with code {process.returncode}; see {dispatcher_log_path}"
                break
            documents = bus_documents(bootstrap_servers, args.topic)
            if negative_verdict is None:
                negative_verdict = first_caused(documents, broken["id"], {INTAKE_VERDICT})
                if negative_verdict is not None:
                    result["negative_verdict"] = negative_verdict
                    if negative_verdict.get("data", {}).get("verdict") != "not-buildable":
                        terminal_status = "negative-proof-failed"
                        terminal_reason = "broken-reference submission did not receive a not-buildable verdict"
                        break
                    with EventPublisher(topic=args.topic, client_id="mp25-e2e-proof-reentry") as publisher:
                        reentry = publish_submission(
                            publisher,
                            title=f"{proof_label.upper()} causally linked re-entry proof {run_id}",
                            work_text=corrected_text,
                            subject=f"{proof_label}-e2e-reentry/{run_id}",
                            caused_by=negative_verdict,
                        )
                    result["reentry_submission"] = reentry
                time.sleep(5)
                continue

            if reentry is not None:
                positive_verdict = first_caused(documents, reentry["id"], {INTAKE_VERDICT})
                if positive_verdict is not None:
                    result["positive_verdict"] = positive_verdict
                    verdict = positive_verdict.get("data", {}).get("verdict")
                    if verdict != "buildable":
                        terminal_status = "positive-proof-failed"
                        terminal_reason = f"corrected re-entry received {verdict!r}, so no construction trigger can honestly be claimed"
                        break
                    positive_pitch = first_caused(documents, positive_verdict["id"], {PITCH_APPROVED})
                    if positive_pitch is not None:
                        result["positive_pitch"] = positive_pitch
                        chain = chain_snapshot(correlation_id, documents)
                        merges = [document for document in chain if document.get("type") in MERGE_TYPES]
                        interventions = [document for document in chain if document.get("type") == INTERVENTION_REQUESTED]
                        if merges:
                            terminal_status = "merged"
                            terminal_reason = "positive re-entry chain reached automatic merge completion"
                            result["merge_completion"] = merges[-1]
                            break
                        if interventions:
                            terminal_status = "escalated"
                            terminal_reason = "chain reached human escalation instead of automatic merge; evidence is recorded honestly"
                            result["interventions"] = interventions
                            break
            time.sleep(10)

        documents = bus_documents(bootstrap_servers, args.topic)
        chain = chain_snapshot(correlation_id, documents)
        implementations = [document for document in chain if document.get("type") in IMPLEMENTATION_TYPES]
        audits = [document for document in chain if document.get("type") in AUDIT_TYPES]
        pitches = []
        if positive_verdict is not None:
            pitches = caused_by(documents, positive_verdict["id"], {PITCH_APPROVED})
        gatekeeper_usage = collect_gatekeeper_usage(
            state_root / "job-logs",
            {broken["id"], reentry["id"] if reentry else ""},
        )
        result.update(
            {
                "finished_at": utc_stamp(),
                "terminal_status": terminal_status,
                "terminal_reason": terminal_reason,
                "target_repository": TARGET_REPOSITORY,
                "base_branch": BASE_BRANCH,
                "proof_filename": proof_filename,
                "causal_chain": chain,
                "chain_fact_count": len(chain),
                "implementation_completions": implementations,
                "audit_completions": audits,
                "positive_trigger_count": len(pitches),
                "exactly_one_positive_trigger": len(pitches) == 1,
                "reentry_causally_linked": bool(reentry and reentry.get("causationid") == negative_verdict.get("id")),
                "negative_feedback": negative_verdict.get("data", {}).get("feedback") if negative_verdict else None,
                "gatekeeper_usage": gatekeeper_usage,
                "dispatcher_log": str(dispatcher_log_path),
                "state_root": str(state_root),
                "limitations": [
                    "automatic merge depends on target-repository checks and merger risk arbitration; escalation is recorded as a chain outcome, not hidden",
                    "this harness uses the operator-selected validation catalog rather than necessarily using the operational default actor images",
                ],
            }
        )
        (output_dir / "e2e-proof.json").write_text(json.dumps(result, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(
            json.dumps(
                {
                    "run_id": run_id,
                    "output": str(output_dir / "e2e-proof.json"),
                    "terminal_status": terminal_status,
                    "exactly_one_positive_trigger": result["exactly_one_positive_trigger"],
                    "reentry_causally_linked": result["reentry_causally_linked"],
                },
                sort_keys=True,
            )
        )
        return 0 if terminal_status == "merged" and result["exactly_one_positive_trigger"] and result["reentry_causally_linked"] else 1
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
