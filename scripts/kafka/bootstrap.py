#!/usr/bin/env python3

import sys

from common import (
    REQUIRED_TOPICS,
    assert_approved_factory_topic,
    broker_error,
    collect_topic_verification,
    create_admin_client,
    required_bootstrap_servers,
    run_command,
    write_json_report,
)
from confluent_kafka import KafkaError, KafkaException
from confluent_kafka.admin import NewTopic

OPERATION = "kafka bootstrap"
TOPIC_NUM_PARTITIONS = 1
TOPIC_REPLICATION_FACTOR = 1


def main() -> int:
    bootstrap_servers = required_bootstrap_servers()
    admin = create_admin_client(bootstrap_servers)

    before = collect_topic_verification(admin, bootstrap_servers)
    missing_before = before["missing_required_topics"]

    if missing_before:
        new_topics = []
        for topic in missing_before:
            assert_approved_factory_topic(topic)
            new_topics.append(
                NewTopic(
                    topic,
                    num_partitions=TOPIC_NUM_PARTITIONS,
                    replication_factor=TOPIC_REPLICATION_FACTOR,
                )
            )

        try:
            creation_futures = admin.create_topics(
                new_topics,
                operation_timeout=10.0,
                request_timeout=10.0,
                validate_only=False,
            )
        except Exception as error:
            raise broker_error("Create factory topics", bootstrap_servers, error) from error

        for topic, future in creation_futures.items():
            try:
                future.result(10.0)
            except KafkaException as error:
                kafka_error = error.args[0] if error.args else None
                if (
                    kafka_error is not None
                    and kafka_error.code() == KafkaError.TOPIC_ALREADY_EXISTS
                ):
                    # A concurrent operator may have created the topic after this command listed
                    # metadata. The post-check below still proves the exact final state.
                    continue
                raise broker_error(
                    f"Create factory topic {topic}", bootstrap_servers, error
                ) from error
            except Exception as error:
                raise broker_error(
                    f"Create factory topic {topic}", bootstrap_servers, error
                ) from error

    after = collect_topic_verification(admin, bootstrap_servers)
    created_topics = [
        topic
        for topic in after["present_required_topics"]
        if topic not in before["present_required_topics"]
    ]

    report = {
        "status": "ok" if after["exact"] else "fail",
        "operation": "bootstrap",
        "bootstrapServers": bootstrap_servers,
        "explicitTopicCreation": True,
        "topicConfig": {
            "numPartitions": TOPIC_NUM_PARTITIONS,
            "replicationFactor": TOPIC_REPLICATION_FACTOR,
        },
        "requiredTopics": list(REQUIRED_TOPICS),
        "missingBefore": missing_before,
        "alreadyPresentBefore": before["present_required_topics"],
        "createdTopics": created_topics,
        "missingAfter": after["missing_required_topics"],
        "unexpectedFactoryTopics": after["unexpected_factory_topics"],
    }
    write_json_report(report)

    if not after["exact"]:
        print(
            "kafka bootstrap failed: required topics are missing or unexpected ai-factory topics are present.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_command(OPERATION, main))
