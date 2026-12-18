#!/usr/bin/env python3
"""MP-04 integration evidence harness for the event CLI.

This harness is evidence tooling, not product code. It invokes the real CLI as
an external process and proves a complete smoke-topic round trip:

- construct-from-parts publish is visible in ``tail`` with valid annotation;
- complete-document publish preserves an extension attribute in ``tail``;
- validation-failing publish attempts write nothing;
- raw non-JSON MP-01 smoke messages are displayed with error annotations
  without crashing tail;
- expected CLI failure modes are clear non-zero failures;
- events/deadletter watermarks and broker topic count are unchanged.

The only topic written by this harness is ``ai-factory.smoke.v1``. Broker
bootstrap configuration is explicit through
``AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS``; there is no default.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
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

from ai_factory_events import construct_event, validate_event  # noqa: E402
from ai_factory_events.publishing import (  # noqa: E402
    BOOTSTRAP_SERVERS_ENV,
    FACTORY_EVENTS_TOPIC,
    SMOKE_TOPIC,
    required_bootstrap_servers,
)

CLI_PATH = REPOSITORY_ROOT / "scripts" / "events" / "event_cli.py"
DEADLETTER_TOPIC = "ai-factory.deadletter.v1"
WATERMARK_TOPICS = (FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC, SMOKE_TOPIC)
FIXTURE_TYPE = "ai_factory.contract_fixture.recorded.v1"
CLI_SOURCE = "urn:ai-factory:producer:event-cli"
ACTOR_ENV = "AI_FACTORY_ACTOR"
ADMIN_TIMEOUT_SECONDS = 10.0


class EvidenceFailure(Exception):
    """Raised when CLI integration evidence cannot be produced or does not match requirements."""


def quiet_logger() -> logging.Logger:
    logger = logging.getLogger("ai_factory_mp04_cli_evidence.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def create_consumer(bootstrap_servers: list[str]) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": ",".join(bootstrap_servers),
            "client.id": "ai-factory-mp04-cli-evidence-consumer",
            # confluent-kafka requires group.id even though this evidence
            # consumer uses manual assignment only and never commits/stores.
            "group.id": f"ai-factory-mp04-cli-evidence-{uuid.uuid4().hex}",
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "allow.auto.create.topics": False,
            "auto.offset.reset": "earliest",
            "enable.partition.eof": False,
            "socket.timeout.ms": 5000,
        },
        logger=quiet_logger(),
    )


def list_topic_set(consumer: Consumer) -> set[str]:
    try:
        metadata = consumer.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:
        raise EvidenceFailure(
            f"cannot list broker topic metadata: {type(error).__name__}: {error}"
        ) from error
    return set(metadata.topics.keys())


def fetch_watermarks(consumer: Consumer) -> dict[str, list[dict[str, int]]]:
    try:
        metadata = consumer.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:
        raise EvidenceFailure(
            f"cannot fetch metadata for watermark evidence: {type(error).__name__}: {error}"
        ) from error

    snapshots: dict[str, list[dict[str, int]]] = {}
    for topic in WATERMARK_TOPICS:
        topic_metadata = metadata.topics.get(topic)
        if topic_metadata is None:
            raise EvidenceFailure(f"required topic {topic} is absent in broker metadata")
        entries: list[dict[str, int]] = []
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


def total_retained_messages(snapshot: list[dict[str, int]]) -> int:
    return sum(entry["high"] - entry["low"] for entry in snapshot)


def run_cli(
    arguments: list[str],
    *,
    env_updates: dict[str, str] | None = None,
    env_removals: list[str] | None = None,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    environment = os.environ.copy()
    for name in env_removals or []:
        environment.pop(name, None)
    environment.update(env_updates or {})
    command = [sys.executable, str(CLI_PATH), *arguments]
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=environment,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise EvidenceFailure(
            f"CLI command timed out after {timeout_seconds:.1f} seconds: {' '.join(arguments)}"
        ) from error
    return {
        "arguments": arguments,
        "exitCode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def require_success(result: dict[str, Any], label: str) -> dict[str, Any]:
    if result["exitCode"] != 0:
        raise EvidenceFailure(
            f"{label} CLI command failed unexpectedly with exit {result['exitCode']}: "
            f"{result['stderr']}"
        )
    if not result["stdout"].strip():
        raise EvidenceFailure(f"{label} CLI command produced no machine-readable stdout")
    try:
        return json.loads(result["stdout"])
    except json.JSONDecodeError as error:
        raise EvidenceFailure(
            f"{label} CLI stdout is not one machine-readable JSON document: {error}; "
            f"stdout={result['stdout']!r}"
        ) from error


def expect_failure(
    result: dict[str, Any],
    *,
    label: str,
    stderr_needles: list[str],
) -> dict[str, Any]:
    passed = result["exitCode"] != 0 and all(
        needle in result["stderr"] for needle in stderr_needles
    )
    return {
        "passed": passed,
        "exitCode": result["exitCode"],
        "stderr": result["stderr"],
        "stdout": result["stdout"],
        "requiredStderrEvidence": stderr_needles,
        "arguments": result["arguments"],
        "label": label,
    }


def parse_tail_lines(result: dict[str, Any]) -> list[dict[str, Any]]:
    if result["exitCode"] != 0:
        raise EvidenceFailure(
            f"tail command failed unexpectedly with exit {result['exitCode']}: {result['stderr']}"
        )
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(result["stdout"].splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise EvidenceFailure(
                f"tail stdout line {line_number} is not machine-readable JSON: {error}"
            ) from error
    return records


def tail_document(record: dict[str, Any]) -> dict[str, Any]:
    decoded = record.get("decoded")
    if not isinstance(decoded, dict):
        return {}
    document = decoded.get("document")
    return document if isinstance(document, dict) else {}


def tail_document_id(record: dict[str, Any]) -> str | None:
    document_id = tail_document(record).get("id")
    return document_id if isinstance(document_id, str) else None


def tail_decoded_section(record: dict[str, Any], section: str) -> dict[str, Any]:
    decoded = record.get("decoded")
    if not isinstance(decoded, dict):
        return {}
    value = decoded.get(section)
    return value if isinstance(value, dict) else {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MP-04 event CLI integration evidence harness (writes only to ai-factory.smoke.v1)."
    )
    parser.add_argument(
        "--delivery-timeout-ms",
        type=int,
        default=5000,
        help="delivery timeout passed to CLI publish commands (default: 5000)",
    )
    parser.add_argument(
        "--tail-timeout-seconds",
        type=float,
        default=10.0,
        help="finite tail timeout passed to the CLI (default: 10.0)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.delivery_timeout_ms <= 0:
        raise EvidenceFailure("--delivery-timeout-ms must be positive")
    if args.tail_timeout_seconds <= 0:
        raise EvidenceFailure("--tail-timeout-seconds must be positive")

    bootstrap_servers = required_bootstrap_servers()
    consumer = create_consumer(bootstrap_servers)

    try:
        topics_before = list_topic_set(consumer)
        watermarks_before = fetch_watermarks(consumer)
        unique_hex = uuid.uuid4().hex
        sequence_number = int(unique_hex[:8], 16) % 1000000 + 1
        fixture_label = f"fixture-cli-{unique_hex}"
        constructed_id = str(uuid.uuid4())
        file_event_id = str(uuid.uuid4())
        actor_suffix = "mp04.evidence"
        file_actor_suffix = "mp04.evidence.file"
        extension_value = f"mp04-{unique_hex[:12]}"

        with tempfile.TemporaryDirectory(prefix="ai-factory-mp04-cli-") as temporary_directory:
            temporary = Path(temporary_directory)
            payload_file = temporary / "constructed-payload.json"
            publish_file = temporary / "publish-file-event.json"
            invalid_payload_file = temporary / "invalid-payload.json"
            invalid_event_file = temporary / "invalid-event.json"

            payload = {
                "fixture_label": fixture_label,
                "sequence_number": sequence_number,
            }
            payload_file.write_text(
                json.dumps(payload, indent=2) + "\n", encoding="utf-8"
            )

            file_event = construct_event(
                type=FIXTURE_TYPE,
                source=CLI_SOURCE,
                actor=f"urn:ai-factory:actor:{file_actor_suffix}",
                subject="contract-fixture/mp04-cli-file-evidence",
                data={
                    "fixture_label": f"{fixture_label}-file",
                    "sequence_number": sequence_number + 1,
                },
                id=file_event_id,
            )
            file_event["evidencemode"] = extension_value
            file_event_issues = validate_event(file_event)
            if file_event_issues:
                raise EvidenceFailure(
                    "internally constructed publish-file document is invalid before CLI execution: "
                    + ", ".join(issue.code for issue in file_event_issues)
                )
            publish_file.write_text(
                json.dumps(file_event, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            invalid_payload = dict(payload)
            invalid_payload["unexpected"] = True
            invalid_payload_file.write_text(
                json.dumps(invalid_payload, indent=2) + "\n", encoding="utf-8"
            )

            invalid_file_event = dict(file_event)
            invalid_file_event["time"] = "0000-01-15T03:04:05Z"
            invalid_event_file.write_text(
                json.dumps(invalid_file_event, indent=2) + "\n", encoding="utf-8"
            )

            publish_constructed_result = run_cli(
                [
                    "publish",
                    "--type",
                    FIXTURE_TYPE,
                    "--actor",
                    actor_suffix,
                    "--data-file",
                    str(payload_file),
                    "--id",
                    constructed_id,
                    "--subject",
                    "contract-fixture/mp04-cli-constructed-evidence",
                    "--topic",
                    SMOKE_TOPIC,
                    "--delivery-timeout-ms",
                    str(args.delivery_timeout_ms),
                ]
            )
            publish_constructed = require_success(
                publish_constructed_result, "constructed publish"
            )

            publish_file_result = run_cli(
                [
                    "publish-file",
                    str(publish_file),
                    "--topic",
                    SMOKE_TOPIC,
                    "--delivery-timeout-ms",
                    str(args.delivery_timeout_ms),
                ]
            )
            publish_file_report = require_success(publish_file_result, "publish-file")

            smoke_before_invalid = fetch_watermarks(consumer)[SMOKE_TOPIC]
            invalid_constructed_result = run_cli(
                [
                    "publish",
                    "--type",
                    FIXTURE_TYPE,
                    "--actor",
                    actor_suffix,
                    "--data-file",
                    str(invalid_payload_file),
                    "--topic",
                    SMOKE_TOPIC,
                    "--delivery-timeout-ms",
                    str(args.delivery_timeout_ms),
                ]
            )
            invalid_file_result = run_cli(
                [
                    "publish-file",
                    str(invalid_event_file),
                    "--topic",
                    SMOKE_TOPIC,
                    "--delivery-timeout-ms",
                    str(args.delivery_timeout_ms),
                ]
            )
            smoke_after_invalid = fetch_watermarks(consumer)[SMOKE_TOPIC]

            invalid_constructed_codes: list[str] = []
            invalid_file_codes: list[str] = []
            for result, target in (
                (invalid_constructed_result, invalid_constructed_codes),
                (invalid_file_result, invalid_file_codes),
            ):
                if result["exitCode"] == 0:
                    continue
                try:
                    report = json.loads(result["stdout"])
                    target.extend(report.get("validation", {}).get("failureCodes", []))
                except json.JSONDecodeError:
                    pass

            failure_modes = {
                "missingActor": expect_failure(
                    run_cli(
                        [
                            "publish",
                            "--type",
                            FIXTURE_TYPE,
                            "--data-file",
                            str(payload_file),
                            "--topic",
                            SMOKE_TOPIC,
                        ],
                        env_removals=[ACTOR_ENV],
                    ),
                    label="missing actor identity",
                    stderr_needles=["missing actor identity", ACTOR_ENV],
                ),
                "missingBrokerConfiguration": expect_failure(
                    run_cli(
                        [
                            "publish",
                            "--type",
                            FIXTURE_TYPE,
                            "--actor",
                            actor_suffix,
                            "--data-file",
                            str(payload_file),
                            "--topic",
                            SMOKE_TOPIC,
                        ],
                        env_removals=[BOOTSTRAP_SERVERS_ENV],
                    ),
                    label="missing broker configuration",
                    stderr_needles=[BOOTSTRAP_SERVERS_ENV, "No default bootstrap URL"],
                ),
                "unreachableBroker": expect_failure(
                    run_cli(
                        [
                            "publish",
                            "--type",
                            FIXTURE_TYPE,
                            "--actor",
                            actor_suffix,
                            "--data-file",
                            str(payload_file),
                            "--topic",
                            SMOKE_TOPIC,
                            "--delivery-timeout-ms",
                            "500",
                        ],
                        env_updates={BOOTSTRAP_SERVERS_ENV: "127.0.0.1:1"},
                        timeout_seconds=max(15.0, args.tail_timeout_seconds + 5.0),
                    ),
                    label="unreachable broker",
                    stderr_needles=["Broker delivery", "failed"],
                ),
                "unreadableFile": expect_failure(
                    run_cli(["validate", str(temporary / "does-not-exist.json")]),
                    label="unreadable file",
                    stderr_needles=["cannot read event file"],
                ),
                "disallowedTailTopic": expect_failure(
                    run_cli(["tail", "unrelated.topic"]),
                    label="disallowed tail topic",
                    stderr_needles=["disallowed topic"],
                ),
                "disallowedPublishTopic": expect_failure(
                    run_cli(
                        [
                            "publish",
                            "--type",
                            FIXTURE_TYPE,
                            "--actor",
                            actor_suffix,
                            "--data-file",
                            str(payload_file),
                            "--topic",
                            DEADLETTER_TOPIC,
                        ]
                    ),
                    label="disallowed publish topic",
                    stderr_needles=["invalid choice", DEADLETTER_TOPIC],
                ),
            }

            approved_read_results = {
                FACTORY_EVENTS_TOPIC: run_cli(
                    [
                        "tail",
                        "--count",
                        "1",
                        "--timeout-seconds",
                        str(args.tail_timeout_seconds),
                        FACTORY_EVENTS_TOPIC,
                    ],
                    timeout_seconds=args.tail_timeout_seconds + 20.0,
                ),
                DEADLETTER_TOPIC: run_cli(
                    [
                        "tail",
                        "--count",
                        "1",
                        "--timeout-seconds",
                        str(args.tail_timeout_seconds),
                        DEADLETTER_TOPIC,
                    ],
                    timeout_seconds=args.tail_timeout_seconds + 20.0,
                ),
            }
            approved_read_record_counts = {
                topic: len(parse_tail_lines(result))
                for topic, result in approved_read_results.items()
            }

            retained_after_invalid = total_retained_messages(smoke_after_invalid)
            tail_count = max(10, retained_after_invalid)
            tail_result = run_cli(
                [
                    "tail",
                    "--count",
                    str(tail_count),
                    "--timeout-seconds",
                    str(args.tail_timeout_seconds),
                    SMOKE_TOPIC,
                ],
                timeout_seconds=args.tail_timeout_seconds + 20.0,
            )
            tail_records = parse_tail_lines(tail_result)

        watermarks_after = fetch_watermarks(consumer)
        topics_after = list_topic_set(consumer)

        constructed_record = next(
            (record for record in tail_records if tail_document_id(record) == constructed_id),
            None,
        )
        file_record = next(
            (record for record in tail_records if tail_document_id(record) == file_event_id),
            None,
        )
        malformed_records = [
            record
            for record in tail_records
            if "event-json-malformed" in record.get("validation", {}).get("failureCodes", [])
        ]

        constructed_checks = {
            "observed": constructed_record is not None,
            "validAnnotation": (
                constructed_record is not None
                and constructed_record.get("validation", {}).get("status") == "valid"
            ),
            "typeCorrect": (
                constructed_record is not None
                and tail_document(constructed_record).get("type") == FIXTURE_TYPE
            ),
            "actorCorrect": (
                constructed_record is not None
                and tail_document(constructed_record).get("actor")
                == f"urn:ai-factory:actor:{actor_suffix}"
            ),
            "correlationCorrect": (
                constructed_record is not None
                and tail_document(constructed_record).get("correlationid") == constructed_id
            ),
            "payloadCorrect": (
                constructed_record is not None
                and tail_decoded_section(constructed_record, "data").get("fixture_label")
                == fixture_label
            ),
        }
        file_checks = {
            "observed": file_record is not None,
            "validAnnotation": (
                file_record is not None
                and file_record.get("validation", {}).get("status") == "valid"
            ),
            "extensionPreserved": (
                file_record is not None
                and tail_decoded_section(file_record, "envelope").get("evidencemode")
                == extension_value
            ),
        }

        events_unchanged = (
            watermarks_before[FACTORY_EVENTS_TOPIC] == watermarks_after[FACTORY_EVENTS_TOPIC]
        )
        deadletter_unchanged = (
            watermarks_before[DEADLETTER_TOPIC] == watermarks_after[DEADLETTER_TOPIC]
        )
        smoke_high_delta = total_highwatermark(watermarks_after[SMOKE_TOPIC]) - total_highwatermark(
            watermarks_before[SMOKE_TOPIC]
        )
        topic_count_unchanged = len(topics_before) == len(topics_after)
        new_topics = sorted(topics_after - topics_before)

        checks = {
            "constructedPublishCliSuccess": publish_constructed.get("status") == "published",
            "publishFileCliSuccess": publish_file_report.get("status") == "published",
            **{f"constructed{name}": value for name, value in constructed_checks.items()},
            **{f"file{name}": value for name, value in file_checks.items()},
            "invalidConstructedRejected": invalid_constructed_result["exitCode"] != 0,
            "invalidConstructedMachineCode": "payload-unknown-field" in invalid_constructed_codes,
            "invalidFileRejected": invalid_file_result["exitCode"] != 0,
            "invalidFileMachineCode": "time-malformed" in invalid_file_codes,
            "smokeWatermarksUnchangedByInvalidAttempts": smoke_before_invalid == smoke_after_invalid,
            "tailExitZeroDespiteMalformedMessages": tail_result["exitCode"] == 0,
            "tailContainsRawNonJsonMp01Messages": len(malformed_records) > 0,
            "tailOutputMachineParseable": True,
            "eventsTopicReadable": approved_read_results[FACTORY_EVENTS_TOPIC]["exitCode"] == 0,
            "deadletterTopicReadable": approved_read_results[DEADLETTER_TOPIC]["exitCode"] == 0,
            "eventsWatermarksUnchanged": events_unchanged,
            "deadletterWatermarksUnchanged": deadletter_unchanged,
            "smokeAdvancedExactlyTwo": smoke_high_delta == 2,
            "topicCountUnchanged": topic_count_unchanged,
            "noNewTopicsCreated": len(new_topics) == 0,
            **{
                f"failureMode{name}": evidence["passed"]
                for name, evidence in failure_modes.items()
            },
        }
        successful = all(checks.values())

        report = {
            "status": "ok" if successful else "fail",
            "operation": "mp04-event-cli-integration-evidence",
            "bootstrapServers": bootstrap_servers,
            "checks": checks,
            "roundTrip": {
                "constructed": {
                    "eventId": constructed_id,
                    "publishStdout": publish_constructed,
                    "tailChecks": constructed_checks,
                    "tailRecord": constructed_record,
                },
                "publishFile": {
                    "eventId": file_event_id,
                    "extensionAttribute": "evidencemode",
                    "extensionValue": extension_value,
                    "publishStdout": publish_file_report,
                    "tailChecks": file_checks,
                    "tailRecord": file_record,
                },
                "tail": {
                    "countRequested": tail_count,
                    "recordsReturned": len(tail_records),
                    "malformedRecordCount": len(malformed_records),
                    "malformedFailureCodeCounts": {
                        "event-json-malformed": len(malformed_records)
                    },
                    "stderr": tail_result["stderr"],
                },
                "approvedTopicReadability": {
                    topic: {
                        "exitCode": result["exitCode"],
                        "recordsReturned": approved_read_record_counts[topic],
                        "stderr": result["stderr"],
                    }
                    for topic, result in approved_read_results.items()
                },
            },
            "invalidPublishNoWriteEvidence": {
                "constructed": {
                    "exitCode": invalid_constructed_result["exitCode"],
                    "stdout": invalid_constructed_result["stdout"],
                    "stderr": invalid_constructed_result["stderr"],
                    "failureCodes": invalid_constructed_codes,
                },
                "publishFile": {
                    "exitCode": invalid_file_result["exitCode"],
                    "stdout": invalid_file_result["stdout"],
                    "stderr": invalid_file_result["stderr"],
                    "failureCodes": invalid_file_codes,
                },
                "smokeWatermarksBeforeAttempts": smoke_before_invalid,
                "smokeWatermarksAfterAttempts": smoke_after_invalid,
            },
            "failureModes": failure_modes,
            "watermarkEvidence": {
                "before": watermarks_before,
                "after": watermarks_after,
                "eventsUnchanged": events_unchanged,
                "deadletterUnchanged": deadletter_unchanged,
                "smokeHighWatermarkDelta": smoke_high_delta,
            },
            "safety": {
                "onlyTopicWritten": SMOKE_TOPIC,
                "topicsNeverWritten": [FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC],
                "topicCountBefore": len(topics_before),
                "topicCountAfter": len(topics_after),
                "newTopicsObserved": new_topics,
                "unrelatedTopicsRead": False,
            },
        }
        print(json.dumps(report, indent=2, ensure_ascii=True))

        if not successful:
            failed = [name for name, passed in checks.items() if not passed]
            print(
                "MP-04 CLI integration evidence failed: checks not satisfied: "
                + ", ".join(failed),
                file=sys.stderr,
            )
            return 1
        return 0
    finally:
        try:
            consumer.close()
        except Exception as error:
            print(
                f"cleanup warning: evidence consumer close failed: {type(error).__name__}: {error}",
                file=sys.stderr,
            )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("MP-04 CLI integration evidence failed: interrupted by operator.", file=sys.stderr)
        sys.exit(130)
    except Exception as error:
        print(
            f"MP-04 CLI integration evidence failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        sys.exit(1)
