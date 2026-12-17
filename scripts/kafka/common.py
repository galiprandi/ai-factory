import json
import logging
import os
import re
import sys
from typing import Any

from confluent_kafka import Consumer, KafkaException, TopicPartition
from confluent_kafka.admin import AdminClient

BOOTSTRAP_SERVERS_ENV = "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"
FACTORY_TOPIC_PREFIX = "ai-factory"

TOPICS = {
    "events": "ai-factory.events.v1",
    "deadletter": "ai-factory.deadletter.v1",
    "smoke": "ai-factory.smoke.v1",
}

REQUIRED_TOPICS = (
    TOPICS["events"],
    TOPICS["deadletter"],
    TOPICS["smoke"],
)

REQUIRED_TOPIC_SET = frozenset(REQUIRED_TOPICS)
ADMIN_TIMEOUT_SECONDS = 10.0
BOOTSTRAP_SERVER_PATTERN = re.compile(r"^(?:\[[^\]]+\]|[^:/]+):(\d+)$")


class ConfigurationError(Exception):
    """Raised when required explicit configuration is missing or malformed."""


class BrokerOperationError(Exception):
    """Raised when a broker operation cannot be completed through the configured external path."""


def assert_approved_factory_topic(topic: str) -> str:
    if topic not in REQUIRED_TOPIC_SET:
        raise ValueError(f"Refusing to operate on non-approved topic: {topic}")
    return topic


def is_factory_namespace_topic(topic: str) -> bool:
    return topic.startswith(FACTORY_TOPIC_PREFIX)


def required_bootstrap_servers() -> list[str]:
    raw_value = os.environ.get(BOOTSTRAP_SERVERS_ENV)

    if raw_value is None or raw_value.strip() == "":
        raise ConfigurationError(
            f"Missing required broker configuration: set {BOOTSTRAP_SERVERS_ENV} explicitly. "
            "No default bootstrap URL is provided."
        )

    servers = [part.strip() for part in raw_value.split(",")]
    if any(part == "" for part in servers):
        raise ConfigurationError(
            f"Invalid {BOOTSTRAP_SERVERS_ENV}: empty entries are not allowed in the "
            "comma-separated bootstrap server list."
        )

    for server in servers:
        validate_bootstrap_server(server)

    return servers



def validate_bootstrap_server(server: str) -> None:
    if "://" in server:
        raise ConfigurationError(
            f'Invalid bootstrap server "{server}": use host:port without a URL scheme.'
        )

    if any(character.isspace() for character in server):
        raise ConfigurationError(
            f'Invalid bootstrap server "{server}": whitespace is not allowed.'
        )

    match = BOOTSTRAP_SERVER_PATTERN.match(server)
    if match is None:
        raise ConfigurationError(f'Invalid bootstrap server "{server}": expected host:port.')

    port = int(match.group(1))
    if port < 1 or port > 65535:
        raise ConfigurationError(
            f'Invalid bootstrap server "{server}": port must be between 1 and 65535.'
        )


def bootstrap_servers_string(bootstrap_servers: list[str]) -> str:
    return ",".join(bootstrap_servers)


def quiet_rdkafka_logger() -> logging.Logger:
    logger = logging.getLogger("ai_factory_mp01.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def create_admin_client(bootstrap_servers: list[str]) -> AdminClient:
    return AdminClient(
        {
            "bootstrap.servers": bootstrap_servers_string(bootstrap_servers),
            "client.id": "ai-factory-mp01-admin",
            "socket.timeout.ms": 5000,
        },
        logger=quiet_rdkafka_logger(),
    )


def create_consumer(bootstrap_servers: list[str], group_id: str, client_id: str) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": bootstrap_servers_string(bootstrap_servers),
            "client.id": client_id,
            "group.id": group_id,
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "allow.auto.create.topics": False,
            "auto.offset.reset": "earliest",
            "enable.partition.eof": False,
            "socket.timeout.ms": 5000,
        },
        logger=quiet_rdkafka_logger(),
    )


def broker_error(action: str, bootstrap_servers: list[str], error: BaseException) -> BrokerOperationError:
    return BrokerOperationError(
        f"{action} failed through configured bootstrap servers "
        f"{bootstrap_servers_string(bootstrap_servers)}: {format_error(error)}"
    )


def get_cluster_metadata(admin: AdminClient, bootstrap_servers: list[str]):
    try:
        return admin.list_topics(timeout=ADMIN_TIMEOUT_SECONDS)
    except Exception as error:  # confluent-kafka exposes broker failures as several exception types
        raise broker_error("List topic metadata", bootstrap_servers, error) from error


def collect_topic_verification(admin: AdminClient, bootstrap_servers: list[str]) -> dict[str, Any]:
    metadata = get_cluster_metadata(admin, bootstrap_servers)
    all_topics = sorted(metadata.topics.keys())
    factory_namespace_topics = [topic for topic in all_topics if is_factory_namespace_topic(topic)]
    present_required_topics = [topic for topic in REQUIRED_TOPICS if topic in all_topics]
    missing_required_topics = [topic for topic in REQUIRED_TOPICS if topic not in all_topics]
    unexpected_factory_topics = [
        topic for topic in factory_namespace_topics if topic not in REQUIRED_TOPIC_SET
    ]
    unrelated_topics = [topic for topic in all_topics if not is_factory_namespace_topic(topic)]

    return {
        "factory_namespace_topics": factory_namespace_topics,
        "present_required_topics": present_required_topics,
        "missing_required_topics": missing_required_topics,
        "unexpected_factory_topics": unexpected_factory_topics,
        "unrelated_topics": unrelated_topics,
        "exact": len(missing_required_topics) == 0 and len(unexpected_factory_topics) == 0,
    }


def required_partition_map(metadata: Any, bootstrap_servers: list[str]) -> dict[str, list[int]]:
    partition_map: dict[str, list[int]] = {}

    for topic in REQUIRED_TOPICS:
        assert_approved_factory_topic(topic)
        topic_metadata = metadata.topics.get(topic)
        if topic_metadata is None:
            raise BrokerOperationError(
                f"Required topic {topic} is absent through configured bootstrap servers "
                f"{bootstrap_servers_string(bootstrap_servers)}."
            )
        if topic_metadata.error is not None:
            raise BrokerOperationError(
                f"Metadata for required topic {topic} contains broker error: {topic_metadata.error}."
            )

        partition_ids = sorted(topic_metadata.partitions.keys())
        if not partition_ids:
            raise BrokerOperationError(f"Required topic {topic} has no partitions in metadata.")
        partition_map[topic] = partition_ids

    return partition_map


def fetch_factory_topic_offsets(
    consumer: Consumer,
    partition_map: dict[str, list[int]],
    bootstrap_servers: list[str],
) -> dict[str, list[dict[str, int]]]:
    snapshots: dict[str, list[dict[str, int]]] = {}

    for topic in REQUIRED_TOPICS:
        assert_approved_factory_topic(topic)
        topic_offsets: list[dict[str, int]] = []
        for partition in partition_map[topic]:
            partition_handle = TopicPartition(topic, partition)
            try:
                watermark = consumer.get_watermark_offsets(
                    partition_handle, timeout=ADMIN_TIMEOUT_SECONDS
                )
            except (KafkaException, RuntimeError) as error:
                raise broker_error(
                    f"Fetch watermark offsets for {topic} partition {partition}",
                    bootstrap_servers,
                    error,
                ) from error

            if watermark is None:
                raise BrokerOperationError(
                    f"Timed out fetching watermark offsets for {topic} partition {partition} "
                    f"through configured bootstrap servers {bootstrap_servers_string(bootstrap_servers)}."
                )

            low, high = watermark
            topic_offsets.append({"partition": partition, "low": low, "high": high})

        snapshots[topic] = topic_offsets

    return snapshots


def write_json_report(report: dict[str, Any]) -> None:
    print(json.dumps(report, indent=2, sort_keys=False))


def format_error(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def run_command(operation: str, main) -> int:
    try:
        return main()
    except KeyboardInterrupt:
        print(f"{operation} failed: interrupted by operator.", file=sys.stderr)
        return 130
    except Exception as error:  # noqa: BLE001 - operational failures must be explicit non-zero outcomes
        print(f"{operation} failed: {format_error(error)}", file=sys.stderr)
        return 1
