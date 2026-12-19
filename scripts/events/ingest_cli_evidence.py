#!/usr/bin/env python3
"""Repeatable MP-06 phase-1 mechanical evidence harness for CLI ``ingest``.

This harness is evidence tooling, not product code. It invokes the real CLI
and the real ingestion API as external processes and proves end to end:

- ``ingest`` happy path against the localhost API writes exactly one
  distinctly marked mechanical ``pitch.approved`` to ``ai-factory.smoke.v1``,
  prints the event id and correlationid, and is independently visible and
  contract-valid in ``tail`` output;
- validation failure surfacing: an invalid submission exits non-zero with the
  API's machine-readable failure codes and writes nothing;
- unreachable API: exits non-zero, fabricates nothing, writes nothing;
- missing actor and unreadable pitch file fail closed before any HTTP attempt;
- mechanical publish/tail round trip for both new MP-06 event types
  (``implementation.completed`` and ``audit.completed``) on smoke only,
  causally chained per the contract rules;
- events/deadletter watermarks are byte-identical before and after the whole
  run: nothing in this harness ever writes to the operational topics.

The only topic written by this harness is ``ai-factory.smoke.v1``. Broker
bootstrap configuration is explicit through
``AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS``; there is no default.

Run from the repository root:

    AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
        .venv/bin/python scripts/events/ingest_cli_evidence.py
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from confluent_kafka import Consumer, TopicPartition  # noqa: E402

from ai_factory_events.publishing import (  # noqa: E402
    BOOTSTRAP_SERVERS_ENV,
    FACTORY_EVENTS_TOPIC,
    SMOKE_TOPIC,
    required_bootstrap_servers,
)

DEADLETTER_TOPIC = "ai-factory.deadletter.v1"
WATERMARK_TOPICS = (FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC, SMOKE_TOPIC)
API_SCRIPT = REPOSITORY_ROOT / "scripts" / "events" / "ingestion_api.py"
CLI_SCRIPT = REPOSITORY_ROOT / "scripts" / "events" / "event_cli.py"
ADMIN_TIMEOUT_SECONDS = 10.0

ACTOR_SUFFIX = "machine.mp06-mechanical-evidence"
ACTOR_URN = f"urn:ai-factory:actor:{ACTOR_SUFFIX}"
PITCH_APPROVED_TYPE = "ai_factory.pitch.approved.v1"
IMPLEMENTATION_TYPE = "ai_factory.implementation.completed.v1"
AUDIT_TYPE = "ai_factory.audit.completed.v1"


class EvidenceFailure(Exception):
    """Raised when evidence cannot be produced because infrastructure failed."""


def quiet_null_logger():
    import logging

    logger = logging.getLogger("ai_factory_mp06_ingest_evidence.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def create_consumer(bootstrap_servers: list[str]) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": ",".join(bootstrap_servers),
            "client.id": "ai-factory-mp06-ingest-evidence-watermarks",
            "group.id": f"ai-factory-mp06-ingest-evidence-{uuid.uuid4().hex}",
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "allow.auto.create.topics": False,
            "auto.offset.reset": "earliest",
            "socket.timeout.ms": 5000,
        },
        logger=quiet_null_logger(),
    )


def fetch_watermarks(consumer: Consumer) -> dict[str, list[dict[str, int]]]:
    try:
        metadata = consumer.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:
        raise EvidenceFailure(
            f"cannot fetch broker metadata for watermark evidence: {type(error).__name__}: {error}"
        ) from error

    snapshots: dict[str, list[dict[str, int]]] = {}
    for topic in WATERMARK_TOPICS:
        topic_metadata = metadata.topics.get(topic)
        if topic_metadata is None:
            raise EvidenceFailure(f"required topic {topic} is absent in broker metadata")
        entries = []
        for partition in sorted(topic_metadata.partitions.keys()):
            try:
                low, high = consumer.get_watermark_offsets(
                    TopicPartition(topic, partition), timeout=ADMIN_TIMEOUT_SECONDS
                )
            except Exception as error:
                raise EvidenceFailure(
                    f"cannot fetch watermarks for {topic} partition {partition}: "
                    f"{type(error).__name__}: {error}"
                ) from error
            entries.append({"partition": partition, "low": low, "high": high})
        snapshots[topic] = entries
    return snapshots


def total_highwatermark(snapshot: list[dict[str, int]]) -> int:
    return sum(entry["high"] for entry in snapshot)


def start_api_server(bootstrap_value: str) -> tuple[subprocess.Popen, dict[str, Any]]:
    env = os.environ.copy()
    env[BOOTSTRAP_SERVERS_ENV] = bootstrap_value
    command = [
        sys.executable,
        str(API_SCRIPT),
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--topic",
        SMOKE_TOPIC,
        "--delivery-timeout-ms",
        "3000",
    ]
    process = subprocess.Popen(
        command,
        cwd=REPOSITORY_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready, _write, _error = select.select([process.stdout], [], [], 5.0)
        if not ready:
            raise EvidenceFailure("ingestion API did not print its startup line within 5 seconds")
        line = process.stdout.readline()
        if not line:
            raise EvidenceFailure("ingestion API exited before startup")
        startup = json.loads(line)
    except Exception:
        process.kill()
        process.wait(timeout=5)
        raise
    if startup.get("publishTopic") != SMOKE_TOPIC:
        process.terminate()
        process.wait(timeout=5)
        raise EvidenceFailure(f"API startup did not select smoke topic: {startup}")
    return process, startup


def stop_api_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def run_cli(args: list[str], *, env_extra: dict[str, str] | None = None) -> dict[str, Any]:
    env = os.environ.copy()
    env.update(env_extra or {})
    completed = subprocess.run(
        [sys.executable, str(CLI_SCRIPT), *args],
        cwd=REPOSITORY_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    stdout_lines = [line for line in completed.stdout.splitlines() if line.strip()]
    return {
        "exit": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "jsonLines": [json.loads(line) for line in stdout_lines],
    }


def cli_tail_smoke(*, count: int = 80) -> list[dict[str, Any]]:
    result = run_cli(["tail", "--count", str(count), SMOKE_TOPIC])
    if result["exit"] != 0:
        raise EvidenceFailure(
            f"event_cli tail failed during independent readback: exit={result['exit']}, "
            f"stderr={result['stderr']}"
        )
    return result["jsonLines"]


def find_event_in_tail(records: list[dict[str, Any]], event_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    matches = []
    for record in records:
        decoded = record.get("decoded")
        document = decoded.get("document") if isinstance(decoded, dict) else None
        if isinstance(document, dict) and document.get("id") == event_id:
            matches.append((record, document))
    if len(matches) == 1:
        return matches[0]
    return None, None


def main() -> int:
    bootstrap_servers = required_bootstrap_servers()
    bootstrap_value = ",".join(bootstrap_servers)
    consumer = create_consumer(bootstrap_servers)
    checks: dict[str, bool] = {}
    details: dict[str, Any] = {}
    api_process: subprocess.Popen | None = None

    try:
        marker = uuid.uuid4().hex
        initial_watermarks = fetch_watermarks(consumer)
        details["initialWatermarks"] = initial_watermarks

        api_process, startup = start_api_server(bootstrap_value)
        port = startup["port"]
        api_url = f"http://127.0.0.1:{port}"
        details["apiStartup"] = startup

        title = f"MECHANICAL EVIDENCE ONLY — MP-06 CLI ingest smoke {marker}"
        pitch_text = (
            "MECHANICAL EVIDENCE ONLY — NOT A REAL PITCH APPROVAL.\n\n"
            "This repeatable MP-06 ingest CLI harness payload exists solely to prove "
            "the CLI/API/SDK/Kafka mechanics against ai-factory.smoke.v1. "
            "It does not approve any pitch and must never be interpreted as operational "
            "factory history.\n\n"
            f"Evidence marker: {marker}\n"
        )

        with tempfile.TemporaryDirectory() as directory:
            pitch_file = Path(directory) / "pitch.md"
            pitch_file.write_text(pitch_text, encoding="utf-8")

            # 1. Happy path: real CLI ingest against the localhost API.
            happy = run_cli(
                [
                    "ingest",
                    "--pitch-file",
                    str(pitch_file),
                    "--title",
                    title,
                    "--actor",
                    ACTOR_SUFFIX,
                    "--api-url",
                    api_url,
                ]
            )
            details["happyPath"] = {"exit": happy["exit"], "stderr": happy["stderr"]}
            happy_report = happy["jsonLines"][0] if happy["jsonLines"] else {}
            happy_event = happy_report.get("event") if isinstance(happy_report.get("event"), dict) else {}
            pitch_id = happy_event.get("id")
            correlation_id = happy_event.get("correlationid")

            checks["happyExitZero"] = happy["exit"] == 0
            checks["happyStderrEmpty"] = happy["stderr"] == ""
            checks["happyStatusPublished"] = happy_report.get("status") == "published"
            checks["happyPrintsEventIdAndCorrelationId"] = (
                isinstance(pitch_id, str) and correlation_id == pitch_id
            )
            checks["happyActorCorrect"] = happy_event.get("actor") == ACTOR_URN

            # Independent readback through the real CLI tail.
            tail_records = cli_tail_smoke()
            pitch_tail_record, pitch_document = find_event_in_tail(tail_records, pitch_id or "")
            checks["happyVisibleExactlyOnceInTail"] = pitch_document is not None
            checks["happyTailValidationValid"] = (
                isinstance(pitch_tail_record, dict)
                and pitch_tail_record.get("validation", {}).get("status") == "valid"
            )
            checks["happyTailTypeCorrect"] = (
                isinstance(pitch_document, dict) and pitch_document.get("type") == PITCH_APPROVED_TYPE
            )
            checks["happyTailRootEvent"] = (
                isinstance(pitch_document, dict)
                and pitch_document.get("correlationid") == pitch_document.get("id")
                and "causationid" not in pitch_document
            )
            checks["happyTailPayloadExact"] = (
                isinstance(pitch_document, dict)
                and pitch_document.get("data") == {"title": title, "pitch_text": pitch_text}
            )
            checks["happyDistinctlyMarked"] = title.startswith("MECHANICAL EVIDENCE ONLY") and (
                "NOT A REAL PITCH APPROVAL" in pitch_text
            )

            # 2. Validation failure surfacing: empty title violates the payload
            # contract server-side; the CLI must exit non-zero, surface the
            # machine-readable code, and write nothing.
            invalid = run_cli(
                [
                    "ingest",
                    "--pitch-file",
                    str(pitch_file),
                    "--title",
                    "",
                    "--actor",
                    ACTOR_SUFFIX,
                    "--api-url",
                    api_url,
                ]
            )
            details["validationFailure"] = {
                "exit": invalid["exit"],
                "stderr": invalid["stderr"],
            }
            invalid_report = invalid["jsonLines"][0] if invalid["jsonLines"] else {}
            invalid_codes = (
                invalid_report.get("validation", {}).get("failureCodes", [])
                if isinstance(invalid_report, dict)
                else []
            )
            checks["validationFailureExitNonZero"] = invalid["exit"] == 6
            checks["validationFailureNotPublished"] = invalid_report.get("published") is False
            checks["validationFailureSurfacesMachineCode"] = "payload-schema-violation" in invalid_codes
            checks["validationFailureStderrSurfacesCode"] = "payload-schema-violation" in invalid["stderr"]

            # 3. Unreachable API: a closed localhost port must produce a clear
            # non-zero exit, no fabricated success, and no write.
            unreachable = run_cli(
                [
                    "ingest",
                    "--pitch-file",
                    str(pitch_file),
                    "--title",
                    title,
                    "--actor",
                    ACTOR_SUFFIX,
                    "--api-url",
                    "http://127.0.0.1:1",
                    "--timeout-seconds",
                    "3",
                ]
            )
            details["unreachableApi"] = {
                "exit": unreachable["exit"],
                "stderr": unreachable["stderr"],
            }
            checks["unreachableApiExitNonZero"] = unreachable["exit"] == 5
            checks["unreachableApiNoFabricatedSuccess"] = (
                "published" not in unreachable["stdout"] and "unreachable" in unreachable["stderr"]
            )

            # 4. Missing actor fails closed before any HTTP attempt.
            env_without_actor = {key: value for key, value in os.environ.items() if key != "AI_FACTORY_ACTOR"}
            missing_actor = subprocess.run(
                [
                    sys.executable,
                    str(CLI_SCRIPT),
                    "ingest",
                    "--pitch-file",
                    str(pitch_file),
                    "--title",
                    title,
                    "--api-url",
                    api_url,
                ],
                cwd=REPOSITORY_ROOT,
                env=env_without_actor,
                text=True,
                capture_output=True,
                timeout=30,
            )
            checks["missingActorExitNonZero"] = missing_actor.returncode == 2
            checks["missingActorClearMessage"] = "missing actor identity" in missing_actor.stderr

            # 5. Unreadable pitch file fails closed before any HTTP attempt.
            unreadable = run_cli(
                [
                    "ingest",
                    "--pitch-file",
                    str(Path(directory) / "does-not-exist.md"),
                    "--title",
                    title,
                    "--actor",
                    ACTOR_SUFFIX,
                    "--api-url",
                    api_url,
                ]
            )
            checks["unreadableFileExitNonZero"] = unreadable["exit"] == 2
            checks["unreadableFileClearMessage"] = "cannot read pitch file" in unreadable["stderr"]

            # 6. Mechanical publish/tail evidence for both new MP-06 event
            # types on smoke only, causally chained per contract rules:
            # implementation caused by the pitch, audit caused by implementation.
            impl_data = Path(directory) / "impl-data.json"
            impl_payload = {
                "outcome": "completed",
                "summary": (
                    "MECHANICAL EVIDENCE ONLY — NOT REAL IMPLEMENTATION WORK. "
                    "Proves implementation.completed publish/tail mechanics on smoke. "
                    f"Evidence marker: {marker}"
                ),
                "repository": "ai-factory/penguin",
                "commit": "mechanical-evidence-no-commit",
                "branch": "mechanical-evidence-no-branch",
            }
            impl_data.write_text(json.dumps(impl_payload), encoding="utf-8")
            impl = run_cli(
                [
                    "publish",
                    "--type",
                    IMPLEMENTATION_TYPE,
                    "--data-file",
                    str(impl_data),
                    "--actor",
                    ACTOR_SUFFIX,
                    "--topic",
                    SMOKE_TOPIC,
                    "--correlation-id",
                    correlation_id or "",
                    "--causation-id",
                    pitch_id or "",
                ]
            )
            details["implementationPublish"] = {"exit": impl["exit"], "stderr": impl["stderr"]}
            impl_report = impl["jsonLines"][0] if impl["jsonLines"] else {}
            impl_event = impl_report.get("event") if isinstance(impl_report.get("event"), dict) else {}
            impl_id = impl_event.get("id")
            checks["implementationPublishExitZero"] = impl["exit"] == 0
            checks["implementationCausalityCorrect"] = (
                impl_event.get("correlationid") == correlation_id
                and impl_event.get("causationid") == pitch_id
            )

            audit_data = Path(directory) / "audit-data.json"
            audit_payload = {
                "verdict": "pass",
                "findings": (
                    "MECHANICAL EVIDENCE ONLY — NOT A REAL AUDIT. "
                    "Proves audit.completed publish/tail mechanics on smoke. "
                    f"Evidence marker: {marker}"
                ),
                "commit": "mechanical-evidence-no-commit",
            }
            audit_data.write_text(json.dumps(audit_payload), encoding="utf-8")
            audit = run_cli(
                [
                    "publish",
                    "--type",
                    AUDIT_TYPE,
                    "--data-file",
                    str(audit_data),
                    "--actor",
                    ACTOR_SUFFIX,
                    "--topic",
                    SMOKE_TOPIC,
                    "--correlation-id",
                    correlation_id or "",
                    "--causation-id",
                    impl_id or "",
                ]
            )
            details["auditPublish"] = {"exit": audit["exit"], "stderr": audit["stderr"]}
            audit_report = audit["jsonLines"][0] if audit["jsonLines"] else {}
            audit_event = audit_report.get("event") if isinstance(audit_report.get("event"), dict) else {}
            audit_id = audit_event.get("id")
            checks["auditPublishExitZero"] = audit["exit"] == 0
            checks["auditCausalityCorrect"] = (
                audit_event.get("correlationid") == correlation_id
                and audit_event.get("causationid") == impl_id
            )

            # Independent tail verification of both new types.
            tail_after = cli_tail_smoke()
            impl_tail_record, impl_tail_document = find_event_in_tail(tail_after, impl_id or "")
            audit_tail_record, audit_tail_document = find_event_in_tail(tail_after, audit_id or "")
            checks["implementationTailValidExactlyOnce"] = (
                impl_tail_document is not None
                and isinstance(impl_tail_record, dict)
                and impl_tail_record.get("validation", {}).get("status") == "valid"
            )
            checks["implementationTailTypeAndPayload"] = (
                isinstance(impl_tail_document, dict)
                and impl_tail_document.get("type") == IMPLEMENTATION_TYPE
                and impl_tail_document.get("data") == impl_payload
                and impl_tail_document.get("causationid") == pitch_id
                and impl_tail_document.get("correlationid") == correlation_id
                and impl_tail_document.get("actor") == ACTOR_URN
            )
            checks["auditTailValidExactlyOnce"] = (
                audit_tail_document is not None
                and isinstance(audit_tail_record, dict)
                and audit_tail_record.get("validation", {}).get("status") == "valid"
            )
            checks["auditTailTypeAndPayload"] = (
                isinstance(audit_tail_document, dict)
                and audit_tail_document.get("type") == AUDIT_TYPE
                and audit_tail_document.get("data") == audit_payload
                and audit_tail_document.get("causationid") == impl_id
                and audit_tail_document.get("correlationid") == correlation_id
                and audit_tail_document.get("actor") == ACTOR_URN
            )
            details["mechanicalChainIds"] = {
                "pitch": pitch_id,
                "implementation": impl_id,
                "audit": audit_id,
                "correlationid": correlation_id,
            }

        # 7. Watermark proofs: events/deadletter byte-identical; smoke advanced
        # by exactly the three expected mechanical writes.
        final_watermarks = fetch_watermarks(consumer)
        details["finalWatermarks"] = final_watermarks
        checks["eventsWatermarksUnchanged"] = (
            initial_watermarks[FACTORY_EVENTS_TOPIC] == final_watermarks[FACTORY_EVENTS_TOPIC]
        )
        checks["deadletterWatermarksUnchanged"] = (
            initial_watermarks[DEADLETTER_TOPIC] == final_watermarks[DEADLETTER_TOPIC]
        )
        smoke_delta = total_highwatermark(final_watermarks[SMOKE_TOPIC]) - total_highwatermark(
            initial_watermarks[SMOKE_TOPIC]
        )
        details["smokeHighWatermarkDelta"] = smoke_delta
        checks["smokeAdvancedExactlyThree"] = smoke_delta == 3

    finally:
        if api_process is not None:
            stop_api_server(api_process)
        try:
            consumer.close()
        except Exception:
            pass

    failed = sorted(name for name, ok in checks.items() if not ok)
    report = {
        "evidence": "mp06-phase1-ingest-cli-mechanical",
        "overallPass": not failed,
        "checks": dict(sorted(checks.items())),
        "failedChecks": failed,
        "details": details,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
