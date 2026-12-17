#!/usr/bin/env python3

import sys
import time
import uuid
from datetime import datetime, timezone

from common import (
    REQUIRED_TOPICS,
    TOPICS,
    BrokerOperationError,
    assert_approved_factory_topic,
    bootstrap_servers_string,
    collect_topic_verification,
    create_admin_client,
    create_consumer,
    fetch_factory_topic_offsets,
    get_cluster_metadata,
    quiet_rdkafka_logger,
    required_bootstrap_servers,
    required_partition_map,
    run_command,
    write_json_report,
)
from confluent_kafka import KafkaError, Producer, TopicPartition

OPERATION = "kafka smoke"
SMOKE_TIMEOUT_SECONDS = 15.0


def decode_message_field(value, field_name: str):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RuntimeError(f"Smoke message {field_name} is not valid UTF-8: {error}") from error


def close_consumer_best_effort(consumer) -> None:
    try:
        consumer.close()
    except Exception as error:  # noqa: BLE001 - cleanup failure must not mask the primary result
        print(
            f"kafka smoke cleanup warning: consumer close failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )


def flush_producer_best_effort(producer) -> None:
    try:
        producer.flush(1.0)
    except Exception as error:  # noqa: BLE001 - cleanup failure must not mask the primary result
        print(
            f"kafka smoke cleanup warning: producer flush failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )


def main() -> int:
    bootstrap_servers = required_bootstrap_servers()
    admin = create_admin_client(bootstrap_servers)

    verification = collect_topic_verification(admin, bootstrap_servers)
    if not verification["exact"]:
        missing = ", ".join(verification["missing_required_topics"]) or "none"
        unexpected = ", ".join(verification["unexpected_factory_topics"]) or "none"
        raise RuntimeError(
            "The factory topic namespace is not bootstrapped exactly. "
            f"Missing: {missing}; unexpected: {unexpected}."
        )

    metadata = get_cluster_metadata(admin, bootstrap_servers)
    partition_map = required_partition_map(metadata, bootstrap_servers)

    smoke_id = str(uuid.uuid4())
    produced_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: UP017 - Python 3.10 compatibility
    raw_message = f"ai-factory-smoke {produced_at} {smoke_id}"
    smoke_topic = assert_approved_factory_topic(TOPICS["smoke"])
    consumer_group_id = f"ai-factory-mp01-smoke-{smoke_id}"

    consumer = create_consumer(
        bootstrap_servers,
        group_id=consumer_group_id,
        client_id="ai-factory-mp01-smoke-consumer",
    )
    producer = None

    try:
        offsets_before = fetch_factory_topic_offsets(consumer, partition_map, bootstrap_servers)

        delivery_reports = []

        def on_delivery(error, message) -> None:
            delivery_reports.append((error, message))

        producer = Producer(
            {
                "bootstrap.servers": bootstrap_servers_string(bootstrap_servers),
                "client.id": "ai-factory-mp01-smoke-producer",
                "allow.auto.create.topics": False,
                "socket.timeout.ms": 5000,
            },
            logger=quiet_rdkafka_logger(),
        )

        try:
            producer.produce(
                topic=smoke_topic,
                key=smoke_id,
                value=raw_message,
                on_delivery=on_delivery,
            )
        except Exception as error:
            raise BrokerOperationError(
                f"Produce smoke message to {smoke_topic} through configured bootstrap servers "
                f"{bootstrap_servers_string(bootstrap_servers)} failed locally: {error}"
            ) from error

        remaining_messages = producer.flush(SMOKE_TIMEOUT_SECONDS)
        if not delivery_reports:
            raise TimeoutError(
                f"Timed out after {SMOKE_TIMEOUT_SECONDS} seconds waiting for smoke message delivery "
                f"to {smoke_topic}; producer queue still contains {remaining_messages} message(s)."
            )

        delivery_error, delivery_message = delivery_reports[0]
        if delivery_error is not None:
            raise BrokerOperationError(
                f"Produce smoke message to {smoke_topic} through configured bootstrap servers "
                f"{bootstrap_servers_string(bootstrap_servers)} failed: {delivery_error}"
            )

        timestamp_type, timestamp_value = delivery_message.timestamp()
        production_metadata = {
            "topicName": delivery_message.topic(),
            "partition": delivery_message.partition(),
            "offset": delivery_message.offset(),
            "timestamp": timestamp_value,
            "timestampType": timestamp_type,
        }

        starting_assignment = [
            TopicPartition(smoke_topic, offset_entry["partition"], offset_entry["high"])
            for offset_entry in offsets_before[smoke_topic]
        ]
        consumer.assign(starting_assignment)

        consumed_message = None
        scanned_messages = 0
        deadline = time.monotonic() + SMOKE_TIMEOUT_SECONDS

        while time.monotonic() < deadline:
            poll_timeout = max(0.0, min(0.5, deadline - time.monotonic()))
            message = consumer.poll(poll_timeout)
            if message is None:
                continue

            message_error = message.error()
            if message_error is not None:
                if message_error.code() == KafkaError._PARTITION_EOF:
                    continue
                raise BrokerOperationError(
                    f"Consume smoke message from {smoke_topic} through configured bootstrap servers "
                    f"{bootstrap_servers_string(bootstrap_servers)} failed: {message_error}"
                )

            if message.topic() != smoke_topic:
                raise RuntimeError(
                    f"Consumer received a message from unexpected topic: {message.topic()}"
                )

            scanned_messages += 1
            key = decode_message_field(message.key(), "key")
            value = decode_message_field(message.value(), "value")

            if value == raw_message:
                consumed_timestamp_type, consumed_timestamp = message.timestamp()
                consumed_message = {
                    "topic": message.topic(),
                    "partition": message.partition(),
                    "offset": message.offset(),
                    "key": key,
                    "value": value,
                    "timestamp": consumed_timestamp,
                    "timestampType": consumed_timestamp_type,
                }
                break

        if consumed_message is None:
            raise TimeoutError(
                f"Timed out after {SMOKE_TIMEOUT_SECONDS} seconds waiting to consume unique smoke "
                f"message {smoke_id} from {smoke_topic}."
            )

        offsets_after = fetch_factory_topic_offsets(consumer, partition_map, bootstrap_servers)

        events_unchanged = offsets_before[TOPICS["events"]] == offsets_after[TOPICS["events"]]
        deadletter_unchanged = (
            offsets_before[TOPICS["deadletter"]] == offsets_after[TOPICS["deadletter"]]
        )
        smoke_offsets_changed = offsets_before[smoke_topic] != offsets_after[smoke_topic]
        consumed_exactly_produced_message = (
            consumed_message["topic"] == smoke_topic
            and consumed_message["key"] == smoke_id
            and consumed_message["value"] == raw_message
        )

        successful = (
            consumed_exactly_produced_message
            and events_unchanged
            and deadletter_unchanged
            and smoke_offsets_changed
        )

        write_json_report(
            {
                "status": "ok" if successful else "fail",
                "operation": "smoke",
                "bootstrapServers": bootstrap_servers,
                "requiredTopics": list(REQUIRED_TOPICS),
                "smokeTopic": smoke_topic,
                "uniqueMessage": {
                    "id": smoke_id,
                    "producedAt": produced_at,
                    "value": raw_message,
                },
                "production": {
                    "onlyTopicWritten": smoke_topic,
                    "autoTopicCreationAllowed": False,
                    "metadata": production_metadata,
                },
                "consumption": {
                    "onlyTopicRead": smoke_topic,
                    "bootstrapServersUsed": bootstrap_servers,
                    "consumerGroupId": consumer_group_id,
                    "manualPartitionAssignment": starting_assignment_to_json(starting_assignment),
                    "autoCommit": False,
                    "autoOffsetStore": False,
                    "autoTopicCreationAllowed": False,
                    "scannedMessagesBeforeMatch": scanned_messages,
                    "message": consumed_message,
                },
                "topicOffsetEvidence": {
                    "before": offsets_before,
                    "after": offsets_after,
                    "eventsUnchanged": events_unchanged,
                    "deadletterUnchanged": deadletter_unchanged,
                    "smokeOffsetsChanged": smoke_offsets_changed,
                },
                "safety": {
                    "noWriteToTopics": [TOPICS["events"], TOPICS["deadletter"]],
                    "unrelatedTopicsRead": False,
                    "unrelatedTopicsWritten": False,
                },
            }
        )

        if not successful:
            print(
                "kafka smoke failed: the consumed message or topic offset evidence did not match the smoke safety requirements.",
                file=sys.stderr,
            )
            return 1

        return 0
    finally:
        close_consumer_best_effort(consumer)
        if producer is not None:
            flush_producer_best_effort(producer)


def starting_assignment_to_json(starting_assignment: list[TopicPartition]) -> list[dict[str, int | str]]:
    return [
        {
            "topic": partition.topic,
            "partition": partition.partition,
            "offset": partition.offset,
        }
        for partition in starting_assignment
    ]


if __name__ == "__main__":
    sys.exit(run_command(OPERATION, main))
