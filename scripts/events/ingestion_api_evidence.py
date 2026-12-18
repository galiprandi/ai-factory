#!/usr/bin/env python3
"""Repeatable MP-05 mechanical ingestion API evidence harness.

This harness is evidence tooling, not product code and not the deferred CLI
ingest command. It proves the real HTTP API end to end while respecting the
MP-05 evidence split:

- the happy path writes exactly one distinctly marked mechanical
  ``pitch.approved`` event to ``ai-factory.smoke.v1`` only;
- the operational events topic is never selected by this harness;
- negative requests are proven not to advance smoke, events, or dead-letter
  watermarks;
- the happy-path message is independently read and contract-validated through
  the real MP-04 ``event_cli.py tail`` command;
- a second server configured with an unreachable broker proves bounded, clear
  broker-down failure.

The mechanical payload begins with ``MECHANICAL EVIDENCE ONLY`` and uses the
machine actor suffix ``machine.mp05-mechanical-evidence`` so repeated runs can
never be confused with the one-shot human approval of MP-05.

Run from the repository root:

    AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
        .venv/bin/python scripts/events/ingestion_api_evidence.py
"""

from __future__ import annotations

import http.client
import json
import os
import select
import subprocess
import sys
import time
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
ENDPOINT_PATH = "/v1/pitch-approvals"
API_SCRIPT = REPOSITORY_ROOT / "scripts" / "events" / "ingestion_api.py"
CLI_SCRIPT = REPOSITORY_ROOT / "scripts" / "events" / "event_cli.py"
PITCH_APPROVED_TYPE = "ai_factory.pitch.approved.v1"
API_ACTOR_SUFFIX = "machine.mp05-mechanical-evidence"
API_ACTOR_URN = "urn:ai-factory:actor:machine.mp05-mechanical-evidence"
API_SOURCE = "urn:ai-factory:producer:ingestion-api"
MAX_REQUEST_BYTES = 1024 * 1024
ADMIN_TIMEOUT_SECONDS = 10.0


class EvidenceFailure(Exception):
    """Raised when evidence cannot be produced because infrastructure failed."""


def quiet_null_logger():
    import logging

    logger = logging.getLogger("ai_factory_mp05_api_evidence.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def create_consumer(bootstrap_servers: list[str]) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": ",".join(bootstrap_servers),
            "client.id": "ai-factory-mp05-api-evidence-watermarks",
            "group.id": f"ai-factory-mp05-api-evidence-{uuid.uuid4().hex}",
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


def start_api_server(
    *,
    bootstrap_servers: str,
    delivery_timeout_ms: int,
) -> tuple[subprocess.Popen, dict[str, Any]]:
    env = os.environ.copy()
    env[BOOTSTRAP_SERVERS_ENV] = bootstrap_servers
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
        str(delivery_timeout_ms),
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
            stderr = process.stderr.read() if process.stderr else ""
            raise EvidenceFailure(f"ingestion API exited before startup; stderr: {stderr}")
        startup = json.loads(line)
    except Exception:
        process.kill()
        process.wait(timeout=5)
        raise

    required_startup = {
        "endpoint": ENDPOINT_PATH,
        "publishTopic": SMOKE_TOPIC,
        "deliveryTimeoutMs": delivery_timeout_ms,
    }
    for key, expected in required_startup.items():
        if startup.get(key) != expected:
            process.terminate()
            process.wait(timeout=5)
            raise EvidenceFailure(
                f"ingestion API startup field {key} is {startup.get(key)!r}, expected {expected!r}"
            )
    if startup.get("host") != "127.0.0.1" or not isinstance(startup.get("port"), int):
        process.terminate()
        process.wait(timeout=5)
        raise EvidenceFailure(f"ingestion API startup did not report a localhost port: {startup}")
    return process, startup


def stop_api_server(process: subprocess.Popen) -> str:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    stderr = ""
    if process.stderr is not None:
        try:
            stderr = process.stderr.read()
        except Exception:
            stderr = ""
    return stderr


def post_jsonish(
    *,
    port: int,
    body: bytes,
    content_type: str | None = "application/json",
    timeout: float = 10.0,
) -> dict[str, Any]:
    headers = {}
    if content_type is not None:
        headers["Content-Type"] = content_type
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("POST", ENDPOINT_PATH, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read()
    finally:
        connection.close()
    try:
        document = json.loads(raw.decode("utf-8"))
    except Exception:
        document = None
    return {
        "status": response.status,
        "reason": response.reason,
        "headers": dict(response.getheaders()),
        "rawBodyLength": len(raw),
        "json": document,
    }


def encode_request(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def response_codes(response: dict[str, Any]) -> list[str]:
    document = response.get("json")
    if not isinstance(document, dict):
        return []
    error = document.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        return [error["code"]]
    validation = document.get("validation")
    if isinstance(validation, dict) and isinstance(validation.get("failureCodes"), list):
        return [str(code) for code in validation["failureCodes"]]
    return []


def cli_tail_smoke(bootstrap_servers: list[str], *, count: int = 50) -> list[dict[str, Any]]:
    env = os.environ.copy()
    env[BOOTSTRAP_SERVERS_ENV] = ",".join(bootstrap_servers)
    command = [
        sys.executable,
        str(CLI_SCRIPT),
        "tail",
        "--count",
        str(count),
        SMOKE_TOPIC,
    ]
    completed = subprocess.run(
        command,
        cwd=REPOSITORY_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    if completed.returncode != 0:
        raise EvidenceFailure(
            "event_cli tail failed during independent readback: "
            f"exit={completed.returncode}, stderr={completed.stderr}"
        )
    records = []
    for line in completed.stdout.splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def mechanical_request(marker: str) -> dict[str, str]:
    title = f"MECHANICAL EVIDENCE ONLY — MP-05 ingestion API smoke {marker}"
    pitch_text = (
        "MECHANICAL EVIDENCE ONLY — NOT A REAL PITCH APPROVAL.\n\n"
        "This repeatable MP-05 ingestion API harness payload exists solely to prove "
        "the HTTP/API/SDK/Kafka mechanics against ai-factory.smoke.v1. "
        "It does not approve any pitch and must never be interpreted as operational "
        "factory history.\n\n"
        f"Evidence marker: {marker}\n"
    )
    return {
        "actor": API_ACTOR_SUFFIX,
        "title": title,
        "pitch_text": pitch_text,
    }


def build_negative_cases(valid: dict[str, str]) -> list[dict[str, Any]]:
    valid_body = encode_request(valid)

    def mutated(name: str, mutate, expected_status: int, expected_code: str) -> dict[str, Any]:
        document = dict(valid)
        mutate(document)
        return {
            "name": name,
            "body": encode_request(document),
            "contentType": "application/json",
            "expectedStatus": expected_status,
            "expectedCode": expected_code,
        }

    cases = [
        {
            "name": "malformed-json",
            "body": b"{not json",
            "contentType": "application/json",
            "expectedStatus": 400,
            "expectedCode": "request-json-malformed",
        },
        {
            "name": "wrong-content-type",
            "body": valid_body,
            "contentType": "text/plain",
            "expectedStatus": 415,
            "expectedCode": "content-type-unsupported",
        },
        {
            "name": "missing-content-type",
            "body": valid_body,
            "contentType": None,
            "expectedStatus": 415,
            "expectedCode": "content-type-missing",
        },
        mutated(
            "missing-actor",
            lambda document: document.pop("actor"),
            400,
            "request-actor-missing",
        ),
        mutated(
            "invalid-actor-suffix",
            lambda document: document.__setitem__("actor", "Human German"),
            422,
            "actor-malformed",
        ),
        mutated(
            "full-actor-urn-rejected",
            lambda document: document.__setitem__("actor", "urn:ai-factory:actor:human.german"),
            400,
            "request-actor-invalid",
        ),
        mutated(
            "missing-title",
            lambda document: document.pop("title"),
            422,
            "payload-schema-violation",
        ),
        mutated(
            "missing-pitch-text",
            lambda document: document.pop("pitch_text"),
            422,
            "payload-schema-violation",
        ),
        mutated(
            "empty-title",
            lambda document: document.__setitem__("title", ""),
            422,
            "payload-schema-violation",
        ),
        mutated(
            "empty-pitch-text",
            lambda document: document.__setitem__("pitch_text", ""),
            422,
            "payload-schema-violation",
        ),
        mutated(
            "extra-unknown-field",
            lambda document: document.__setitem__("unexpected", True),
            400,
            "request-unknown-field",
        ),
        mutated(
            "wrong-type-title",
            lambda document: document.__setitem__("title", 42),
            422,
            "payload-schema-violation",
        ),
        mutated(
            "wrong-type-pitch-text",
            lambda document: document.__setitem__("pitch_text", None),
            422,
            "payload-schema-violation",
        ),
        {
            "name": "oversized-input",
            "body": b" " * (MAX_REQUEST_BYTES + 1),
            "contentType": "application/json",
            "expectedStatus": 413,
            "expectedCode": "request-body-too-large",
        },
        {
            "name": "duplicate-request-member",
            "body": (
                b'{"actor":"machine.mp05-mechanical-evidence",'
                b'"actor":"machine.mp05-mechanical-evidence","title":"x","pitch_text":"x"}'
            ),
            "contentType": "application/json",
            "expectedStatus": 400,
            "expectedCode": "request-duplicate-member",
        },
        {
            "name": "non-object-json",
            "body": b"[]",
            "contentType": "application/json",
            "expectedStatus": 400,
            "expectedCode": "request-json-not-object",
        },
    ]
    return cases


def main() -> int:
    bootstrap_servers = required_bootstrap_servers()
    bootstrap_value = ",".join(bootstrap_servers)
    consumer = create_consumer(bootstrap_servers)
    api_process: subprocess.Popen | None = None
    broker_down_process: subprocess.Popen | None = None

    try:
        marker = uuid.uuid4().hex
        valid = mechanical_request(marker)
        initial_watermarks = fetch_watermarks(consumer)

        api_process, startup = start_api_server(
            bootstrap_servers=bootstrap_value,
            delivery_timeout_ms=2000,
        )
        port = startup["port"]

        # 1. Happy path: exactly one marked mechanical write to smoke.
        happy_response = post_jsonish(port=port, body=encode_request(valid))
        happy_document = happy_response["json"]
        if not isinstance(happy_document, dict):
            raise EvidenceFailure(f"happy-path response was not JSON: {happy_response}")

        happy_event = happy_document.get("event") if isinstance(happy_document.get("event"), dict) else {}
        happy_delivery = (
            happy_document.get("delivery") if isinstance(happy_document.get("delivery"), dict) else {}
        )
        event_id = happy_event.get("id")
        correlation_id = happy_event.get("correlationid")

        tail_records = cli_tail_smoke(bootstrap_servers, count=50)
        matching_records = []
        if isinstance(event_id, str):
            for record in tail_records:
                decoded = record.get("decoded")
                document = decoded.get("document") if isinstance(decoded, dict) else None
                if isinstance(document, dict) and document.get("id") == event_id:
                    matching_records.append((record, document))

        tail_match = matching_records[0] if matching_records else (None, None)
        tail_record, tail_document = tail_match
        after_happy_watermarks = fetch_watermarks(consumer)

        smoke_initial_high = total_highwatermark(initial_watermarks[SMOKE_TOPIC])
        smoke_after_happy_high = total_highwatermark(after_happy_watermarks[SMOKE_TOPIC])
        events_happy_unchanged = (
            initial_watermarks[FACTORY_EVENTS_TOPIC] == after_happy_watermarks[FACTORY_EVENTS_TOPIC]
        )
        deadletter_happy_unchanged = (
            initial_watermarks[DEADLETTER_TOPIC] == after_happy_watermarks[DEADLETTER_TOPIC]
        )

        happy_checks = {
            "serverStartupUsedSmokeConfiguration": startup.get("publishTopic") == SMOKE_TOPIC,
            "happyStatus201": happy_response["status"] == 201,
            "happyPublishedTrue": happy_document.get("published") is True,
            "happyRequiredMetadataPresent": all(
                isinstance(happy_delivery.get(key), int)
                for key in ("partition", "offset")
            )
            and happy_delivery.get("topic") == SMOKE_TOPIC
            and isinstance(event_id, str)
            and correlation_id == event_id,
            "happyVisibleInIndependentCliTail": tail_document is not None,
            "happyExactlyOneTailMatch": len(matching_records) == 1,
            "happyTailValidationValid": (
                isinstance(tail_record, dict)
                and tail_record.get("validation", {}).get("status") == "valid"
            ),
            "happyTailTypeCorrect": isinstance(tail_document, dict)
            and tail_document.get("type") == PITCH_APPROVED_TYPE,
            "happyTailActorCorrect": isinstance(tail_document, dict)
            and tail_document.get("actor") == API_ACTOR_URN,
            "happyTailSourceCorrect": isinstance(tail_document, dict)
            and tail_document.get("source") == API_SOURCE,
            "happyTailPayloadExact": isinstance(tail_document, dict)
            and tail_document.get("data")
            == {"title": valid["title"], "pitch_text": valid["pitch_text"]},
            "happyTailRootEvent": isinstance(tail_document, dict)
            and tail_document.get("correlationid") == tail_document.get("id")
            and "causationid" not in tail_document,
            "happyTailKeyIsCorrelationid": isinstance(tail_record, dict)
            and isinstance(tail_record.get("key"), dict)
            and tail_record["key"].get("value") == correlation_id,
            "happyDeliveryMatchesTail": isinstance(tail_record, dict)
            and tail_record.get("partition") == happy_delivery.get("partition")
            and tail_record.get("offset") == happy_delivery.get("offset")
            and tail_record.get("topic") == happy_delivery.get("topic"),
            "smokeAdvancedExactlyOneForHappyPath": smoke_after_happy_high - smoke_initial_high == 1,
            "eventsUnchangedByHappyPath": events_happy_unchanged,
            "deadletterUnchangedByHappyPath": deadletter_happy_unchanged,
            "mechanicalEvidenceDistinctlyMarked": valid["title"].startswith("MECHANICAL EVIDENCE ONLY")
            and "NOT A REAL PITCH APPROVAL" in valid["pitch_text"]
            and valid["actor"] == API_ACTOR_SUFFIX,
        }

        # 2. Negative matrix after the happy write. Every case must fail with
        # the expected machine-readable code, and the aggregate watermark proof
        # must show zero bytes written by the whole matrix.
        negative_before = fetch_watermarks(consumer)
        negative_results = []
        for case in build_negative_cases(valid):
            response = post_jsonish(
                port=port,
                body=case["body"],
                content_type=case["contentType"],
                timeout=15.0,
            )
            codes = response_codes(response)
            negative_results.append(
                {
                    "name": case["name"],
                    "expectedStatus": case["expectedStatus"],
                    "actualStatus": response["status"],
                    "expectedCode": case["expectedCode"],
                    "actualCodes": codes,
                    "statusMatches": response["status"] == case["expectedStatus"],
                    "codeMatches": case["expectedCode"] in codes,
                    "publishedFalse": isinstance(response.get("json"), dict)
                    and response["json"].get("published") is False,
                }
            )
        negative_after = fetch_watermarks(consumer)
        negative_watermarks_unchanged = negative_before == negative_after
        negative_cases_passed = all(
            result["statusMatches"] and result["codeMatches"] and result["publishedFalse"]
            for result in negative_results
        )

        # 3. Broker-down evidence on a second API instance. The request itself
        # is valid; only the configured broker is unreachable.
        unreachable_bootstrap = "127.0.0.1:1"
        broker_down_process, broker_down_startup = start_api_server(
            bootstrap_servers=unreachable_bootstrap,
            delivery_timeout_ms=100,
        )
        broker_down_start = time.monotonic()
        broker_down_response = post_jsonish(
            port=broker_down_startup["port"],
            body=encode_request(valid),
            timeout=10.0,
        )
        broker_down_elapsed = time.monotonic() - broker_down_start
        broker_down_document = broker_down_response["json"]
        broker_down_codes = response_codes(broker_down_response)
        broker_down_checks = {
            "brokerDownStatus503": broker_down_response["status"] == 503,
            "brokerDownMachineCode": "event-publish-failed" in broker_down_codes,
            "brokerDownNoSilentSuccess": isinstance(broker_down_document, dict)
            and broker_down_document.get("published") is False,
            "brokerDownBounded": broker_down_elapsed < 8.0,
        }

        final_events_watermarks = fetch_watermarks(consumer)[FACTORY_EVENTS_TOPIC]
        events_still_initial = final_events_watermarks == initial_watermarks[FACTORY_EVENTS_TOPIC]

        checks = {
            **happy_checks,
            "negativeMatrixAllCasesPassed": negative_cases_passed,
            "negativeMatrixWatermarksUnchanged": negative_watermarks_unchanged,
            **broker_down_checks,
            "eventsTopicUnchangedByWholeMechanicalRun": events_still_initial,
        }
        successful = all(checks.values())

        report = {
            "status": "ok" if successful else "fail",
            "operation": "mp05-ingestion-api-mechanical-evidence",
            "repeatableMechanicalEvidenceOnly": True,
            "writeTarget": SMOKE_TOPIC,
            "operationalEventsTopicTargeted": False,
            "marker": marker,
            "server": {
                "endpoint": ENDPOINT_PATH,
                "startup": startup,
                "singleThreadedStdlibServer": True,
                "authentication": "none-v1-laboratory-posture",
            },
            "happyPath": {
                "requestActorSuffix": valid["actor"],
                "title": valid["title"],
                "pitchTextMarkerOnly": valid["pitch_text"].splitlines()[0],
                "responseStatus": happy_response["status"],
                "response": happy_document,
                "independentCliTail": {
                    "command": "event_cli.py tail --count 50 ai-factory.smoke.v1",
                    "matchingRecords": len(matching_records),
                    "recordMetadata": {
                        "topic": tail_record.get("topic") if isinstance(tail_record, dict) else None,
                        "partition": tail_record.get("partition") if isinstance(tail_record, dict) else None,
                        "offset": tail_record.get("offset") if isinstance(tail_record, dict) else None,
                    },
                    "validation": tail_record.get("validation") if isinstance(tail_record, dict) else None,
                },
            },
            "negativeMatrix": {
                "cases": negative_results,
                "watermarksBefore": negative_before,
                "watermarksAfter": negative_after,
                "watermarksUnchanged": negative_watermarks_unchanged,
            },
            "brokerDown": {
                "unreachableBootstrap": unreachable_bootstrap,
                "elapsedSeconds": broker_down_elapsed,
                "responseStatus": broker_down_response["status"],
                "response": broker_down_document,
                "checks": broker_down_checks,
            },
            "watermarkEvidence": {
                "initial": initial_watermarks,
                "afterHappyPath": after_happy_watermarks,
                "negativeBefore": negative_before,
                "negativeAfter": negative_after,
                "smokeHighWatermarkDeltaForHappyPath": smoke_after_happy_high - smoke_initial_high,
                "eventsTopicInitialHighWatermark": total_highwatermark(
                    initial_watermarks[FACTORY_EVENTS_TOPIC]
                ),
                "eventsTopicFinal": final_events_watermarks,
            },
            "checks": checks,
        }
        print(json.dumps(report, indent=2, ensure_ascii=False))

        if not successful:
            failed = [name for name, passed in checks.items() if not passed]
            print(
                "MP-05 ingestion API mechanical evidence failed; unsatisfied checks: "
                + ", ".join(failed),
                file=sys.stderr,
            )
            return 1
        return 0
    finally:
        if api_process is not None:
            stop_api_server(api_process)
        if broker_down_process is not None:
            stop_api_server(broker_down_process)
        try:
            consumer.close()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("MP-05 ingestion API mechanical evidence failed: interrupted", file=sys.stderr)
        sys.exit(130)
    except Exception as error:
        print(
            f"MP-05 ingestion API mechanical evidence failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        sys.exit(1)
