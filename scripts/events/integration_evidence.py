#!/usr/bin/env python3
"""MP-03 integration evidence harness for the AI factory event SDK.

This harness is evidence tooling, not product code. It proves the SDK publish
path end-to-end against the real Kafka-compatible broker while respecting the
factory safety constraints:

- it writes exclusively to `ai-factory.smoke.v1` through the SDK publisher;
- it consumes back only from `ai-factory.smoke.v1` using manual partition
  assignment, as evidence — the SDK itself exposes no consumption API;
- it proves byte-exact structured CloudEvents JSON round-trip, exact key and
  content-type header mapping, and broker delivery metadata;
- it proves a validation-failing publish attempt writes nothing;
- it proves `ai-factory.events.v1` and `ai-factory.deadletter.v1` watermarks
  are unchanged by all operations.

Broker bootstrap configuration is explicit through
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS; there is no default. The harness exits
non-zero with a clear failure message when configuration is missing or the
broker is unreachable.

Run from the repository root:

    AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
        .venv/bin/python scripts/events/integration_evidence.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT))

from confluent_kafka import Consumer, KafkaError, TopicPartition  # noqa: E402
from confluent_kafka.admin import AdminClient  # noqa: E402

from ai_factory_events import (  # noqa: E402
    EventPublisher,
    EventValidationError,
    construct_event,
    serialize_event,
    validate_event,
)
from ai_factory_events.publishing import (  # noqa: E402
    BOOTSTRAP_SERVERS_ENV,
    FACTORY_EVENTS_TOPIC,
    SMOKE_TOPIC,
    required_bootstrap_servers,
)

DEADLETTER_TOPIC = "ai-factory.deadletter.v1"
REQUIRED_TOPICS = (FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC, SMOKE_TOPIC)
REQUIRED_TOPIC_SET = frozenset(REQUIRED_TOPICS)
FACTORY_TOPIC_PREFIX = "ai-factory"
ADMIN_TIMEOUT_SECONDS = 10.0
CONSUME_TIMEOUT_SECONDS = 30.0

FIXTURE_TYPE = "ai_factory.contract_fixture.recorded.v1"
EVIDENCE_SOURCE = "urn:ai-factory:producer:sdk.integration-evidence"
EVIDENCE_ACTOR = "urn:ai-factory:actor:sdk.integration-evidence"


class EvidenceFailure(Exception):
    """Raised when integration evidence cannot be produced or does not match requirements."""


def quiet_null_logger():
    import logging

    logger = logging.getLogger("ai_factory_mp03_evidence.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def create_admin_client(bootstrap_servers: list[str]) -> AdminClient:
    return AdminClient(
        {
            "bootstrap.servers": ",".join(bootstrap_servers),
            "client.id": "ai-factory-mp03-evidence-admin",
            "socket.timeout.ms": 5000,
        },
        logger=quiet_null_logger(),
    )


def create_consumer(bootstrap_servers: list[str], group_id: str) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": ",".join(bootstrap_servers),
            "client.id": "ai-factory-mp03-evidence-consumer",
            "group.id": group_id,
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "allow.auto.create.topics": False,
            "auto.offset.reset": "earliest",
            "enable.partition.eof": False,
            "socket.timeout.ms": 5000,
        },
        logger=quiet_null_logger(),
    )


def list_topic_set(admin: AdminClient, bootstrap_servers: list[str]) -> set[str]:
    try:
        metadata = admin.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:
        raise EvidenceFailure(
            f"Cannot list topic metadata through configured bootstrap servers "
            f"{','.join(bootstrap_servers)}: {type(error).__name__}: {error}"
        ) from error
    return set(metadata.topics.keys())


def verify_exact_namespace(admin: AdminClient, bootstrap_servers: list[str]) -> set[str]:
    try:
        metadata = admin.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:
        raise EvidenceFailure(
            f"Cannot list topic metadata through configured bootstrap servers "
            f"{','.join(bootstrap_servers)}: {type(error).__name__}: {error}"
        ) from error

    all_topics = set(metadata.topics.keys())
    missing = [topic for topic in REQUIRED_TOPICS if topic not in all_topics]
    unexpected = [
        topic
        for topic in all_topics
        if topic.startswith(FACTORY_TOPIC_PREFIX) and topic not in REQUIRED_TOPIC_SET
    ]
    if missing or unexpected:
        raise EvidenceFailure(
            "The factory topic namespace is not bootstrapped exactly. "
            f"Missing: {', '.join(missing) or 'none'}; unexpected: {', '.join(unexpected) or 'none'}."
        )

    partition_counts = {topic: len(metadata.topics[topic].partitions) for topic in REQUIRED_TOPICS}
    if any(count == 0 for count in partition_counts.values()):
        raise EvidenceFailure(f"Required topics have no partitions in metadata: {partition_counts}")
    return all_topics


def fetch_watermarks(
    consumer: Consumer, bootstrap_servers: list[str]
) -> dict[str, list[dict[str, int]]]:
    try:
        metadata = consumer.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:
        raise EvidenceFailure(
            f"Cannot fetch metadata for watermark evidence through configured bootstrap servers "
            f"{','.join(bootstrap_servers)}: {type(error).__name__}: {error}"
        ) from error

    snapshots: dict[str, list[dict[str, int]]] = {}
    for topic in REQUIRED_TOPICS:
        topic_metadata = metadata.topics.get(topic)
        if topic_metadata is None:
            raise EvidenceFailure(f"Required topic {topic} is absent in consumer metadata.")
        entries = []
        for partition in sorted(topic_metadata.partitions.keys()):
            try:
                low, high = consumer.get_watermark_offsets(
                    TopicPartition(topic, partition), timeout=ADMIN_TIMEOUT_SECONDS
                )
            except Exception as error:
                raise EvidenceFailure(
                    f"Cannot fetch watermark offsets for {topic} partition {partition}: "
                    f"{type(error).__name__}: {error}"
                ) from error
            entries.append({"partition": partition, "low": low, "high": high})
        snapshots[topic] = entries
    return snapshots


def total_highwatermark(snapshot: list[dict[str, int]]) -> int:
    return sum(entry["high"] for entry in snapshot)


def consume_exact_message(
    consumer: Consumer,
    starting_assignment: list[TopicPartition],
    expected_value: bytes,
    deadline_seconds: float,
) -> dict:
    consumer.assign(starting_assignment)
    deadline = time.monotonic() + deadline_seconds
    scanned = 0

    while time.monotonic() < deadline:
        poll_timeout = max(0.0, min(0.5, deadline - time.monotonic()))
        message = consumer.poll(poll_timeout)
        if message is None:
            continue
        message_error = message.error()
        if message_error is not None:
            if message_error.code() == KafkaError._PARTITION_EOF:
                continue
            raise EvidenceFailure(
                f"Consume from {SMOKE_TOPIC} failed: {message_error}"
            )
        if message.topic() != SMOKE_TOPIC:
            raise EvidenceFailure(
                f"Consumer received a message from unexpected topic: {message.topic()}"
            )

        scanned += 1
        if message.value() == expected_value:
            headers = message.headers() or []
            return {
                "topic": message.topic(),
                "partition": message.partition(),
                "offset": message.offset(),
                "key": message.key().decode("utf-8") if message.key() else None,
                "headers": [
                    [name, value.decode("utf-8") if isinstance(value, bytes) else value]
                    for name, value in headers
                ],
                "valueUtf8": message.value().decode("utf-8"),
                "scannedMessagesBeforeMatch": scanned,
            }

    raise EvidenceFailure(
        f"Timed out after {deadline_seconds} seconds waiting to consume the published evidence "
        f"message from {SMOKE_TOPIC}."
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MP-03 SDK integration evidence harness (writes only to ai-factory.smoke.v1)."
    )
    parser.add_argument(
        "--delivery-timeout-ms",
        type=int,
        default=30000,
        help="explicit delivery.timeout.ms for the evidence publisher (default: 30000)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    bootstrap_servers = required_bootstrap_servers()

    admin = create_admin_client(bootstrap_servers)
    consumer_group_id = f"ai-factory-mp03-evidence-{uuid.uuid4().hex}"
    consumer = create_consumer(bootstrap_servers, consumer_group_id)
    publisher = None

    try:
        topics_before = verify_exact_namespace(admin, bootstrap_servers)
        watermarks_before = fetch_watermarks(consumer, bootstrap_servers)

        # 1. construct a unique fixture event through the SDK
        unique_hex = uuid.uuid4().hex
        event = construct_event(
            type=FIXTURE_TYPE,
            source=EVIDENCE_SOURCE,
            actor=EVIDENCE_ACTOR,
            subject="contract-fixture/integration-evidence",
            data={
                "fixture_label": f"fixture-integration-{unique_hex}",
                "sequence_number": int(unique_hex[:8], 16) % 1000000 + 1,
            },
        )
        construction_issues = validate_event(event)
        if construction_issues:
            raise EvidenceFailure(
                "SDK-constructed evidence event is unexpectedly invalid: "
                + "; ".join(f"{issue.code}: {issue.message}" for issue in construction_issues)
            )
        expected_value = serialize_event(event)

        # 2. publish through the SDK publisher, only to the smoke topic
        publisher = EventPublisher(
            topic=SMOKE_TOPIC, delivery_timeout_ms=args.delivery_timeout_ms
        )
        delivery = publisher.publish(event)

        # 3. consume back from pre-publish high watermarks and verify exact mapping
        starting_assignment = [
            TopicPartition(SMOKE_TOPIC, entry["partition"], entry["high"])
            for entry in watermarks_before[SMOKE_TOPIC]
        ]
        consumed = consume_exact_message(
            consumer, starting_assignment, expected_value, CONSUME_TIMEOUT_SECONDS
        )

        roundtrip_checks = {
            "valueBytesExactRoundtrip": consumed["valueUtf8"].encode("utf-8") == expected_value,
            "keyEqualsCorrelationid": consumed["key"] == event["correlationid"],
            "contentTypeHeaderExact": consumed["headers"] == [
                ["content-type", "application/cloudevents+json; charset=UTF-8"]
            ],
            "consumedOffsetMatchesDelivery": (
                consumed["partition"] == delivery.partition
                and consumed["offset"] == delivery.offset
                and consumed["topic"] == delivery.topic
            ),
        }

        # 4. validation-failing publish attempt must write nothing
        smoke_before_invalid_attempt = fetch_watermarks(consumer, bootstrap_servers)[SMOKE_TOPIC]
        invalid_event = dict(event)
        invalid_event["time"] = "0000-01-15T03:04:05Z"  # year 0000: invalid per factory profile
        invalid_event["id"] = str(uuid.uuid4())
        invalid_event["correlationid"] = invalid_event["id"]
        validation_error = None
        try:
            publisher.publish(invalid_event)
        except EventValidationError as error:
            validation_error = error
        smoke_after_invalid_attempt = fetch_watermarks(consumer, bootstrap_servers)[SMOKE_TOPIC]
        invalid_attempt_checks = {
            "validationErrorRaised": validation_error is not None,
            "failureCodes": sorted(validation_error.codes) if validation_error else [],
            "smokeWatermarksUnchanged": (
                smoke_before_invalid_attempt == smoke_after_invalid_attempt
            ),
        }

        # 5. final watermark comparison for the protected topics
        watermarks_after = fetch_watermarks(consumer, bootstrap_servers)
        events_unchanged = (
            watermarks_before[FACTORY_EVENTS_TOPIC] == watermarks_after[FACTORY_EVENTS_TOPIC]
        )
        deadletter_unchanged = (
            watermarks_before[DEADLETTER_TOPIC] == watermarks_after[DEADLETTER_TOPIC]
        )
        smoke_high_before = total_highwatermark(watermarks_before[SMOKE_TOPIC])
        smoke_high_after = total_highwatermark(watermarks_after[SMOKE_TOPIC])
        smoke_advanced_exactly_one = smoke_high_after - smoke_high_before == 1

        # 6. measured topic-set comparison: no topic may be created by the run
        topics_after = list_topic_set(admin, bootstrap_servers)
        new_topics_observed = sorted(topics_after - topics_before)
        no_new_topics_created = len(new_topics_observed) == 0

        all_checks = {
            **roundtrip_checks,
            "validationErrorRaised": invalid_attempt_checks["validationErrorRaised"],
            "smokeWatermarksUnchangedByInvalidAttempt": invalid_attempt_checks[
                "smokeWatermarksUnchanged"
            ],
            "eventsWatermarksUnchanged": events_unchanged,
            "deadletterWatermarksUnchanged": deadletter_unchanged,
            "smokeAdvancedExactlyOne": smoke_advanced_exactly_one,
            "noNewTopicsCreated": no_new_topics_created,
        }
        successful = all(all_checks.values())

        report = {
            "status": "ok" if successful else "fail",
            "operation": "mp03-sdk-integration-evidence",
            "bootstrapServers": bootstrap_servers,
            "checks": all_checks,
            "producerConfig": publisher.producer_config,
            "event": {
                "id": event["id"],
                "correlationid": event["correlationid"],
                "type": event["type"],
                "time": event["time"],
                "serializedUtf8": expected_value.decode("utf-8"),
                "serializedLengthBytes": len(expected_value),
            },
            "publish": {
                "topic": SMOKE_TOPIC,
                "deliveryMetadata": {
                    "topic": delivery.topic,
                    "partition": delivery.partition,
                    "offset": delivery.offset,
                },
            },
            "consumption": {
                "onlyTopicRead": SMOKE_TOPIC,
                "consumerGroupId": consumer_group_id,
                "manualPartitionAssignment": [
                    {
                        "topic": tp.topic,
                        "partition": tp.partition,
                        "offset": tp.offset,
                    }
                    for tp in starting_assignment
                ],
                "message": consumed,
                "roundtripChecks": roundtrip_checks,
            },
            "validationFailureNoWriteEvidence": {
                "attemptedMutation": "time set to year 0000 (0000-01-15T03:04:05Z)",
                "validationErrorRaised": invalid_attempt_checks["validationErrorRaised"],
                "failureCodes": invalid_attempt_checks["failureCodes"],
                "smokeWatermarksBeforeAttempt": smoke_before_invalid_attempt,
                "smokeWatermarksAfterAttempt": smoke_after_invalid_attempt,
                "smokeWatermarksUnchanged": invalid_attempt_checks["smokeWatermarksUnchanged"],
            },
            "watermarkEvidence": {
                "before": watermarks_before,
                "after": watermarks_after,
                "eventsUnchanged": events_unchanged,
                "deadletterUnchanged": deadletter_unchanged,
                "smokeHighWatermarkDelta": smoke_high_after - smoke_high_before,
            },
            "safety": {
                "onlyTopicWritten": SMOKE_TOPIC,
                "topicsNeverWritten": [FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC],
                "noNewTopicsCreated": no_new_topics_created,
                "topicSetEvidence": {
                    "topicCountBefore": len(topics_before),
                    "topicCountAfter": len(topics_after),
                    "newTopicsObserved": new_topics_observed,
                },
                "unrelatedTopicsRead": False,
            },
        }
        print(json.dumps(report, indent=2))

        if not successful:
            failed = [name for name, ok in all_checks.items() if not ok]
            print(
                f"integration evidence failed: checks not satisfied: {', '.join(failed)}",
                file=sys.stderr,
            )
            return 1
        return 0
    finally:
        try:
            consumer.close()
        except Exception as error:
            print(
                f"cleanup warning: consumer close failed: {type(error).__name__}: {error}",
                file=sys.stderr,
            )
        if publisher is not None:
            publisher.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("integration evidence failed: interrupted by operator.", file=sys.stderr)
        sys.exit(130)
    except Exception as error:
        print(
            f"integration evidence failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        sys.exit(1)
