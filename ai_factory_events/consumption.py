"""Read/replay substrate for approved AI factory topics.

This module is deliberately a consumption *substrate*, not an actor-oriented
consumer API. It exposes finite replay from the beginning of an approved
factory topic using manual partition assignment only. There is no subscription
API, no offset-commit API, no stored consumer position, and no durable consumer
group identity. The underlying Kafka client requires a ``group.id`` key even
for manual assignment; the SDK therefore generates a fresh ephemeral value for
every replay while disabling both committing and offset storage.

Every yielded message is independent of the Kafka client object and carries
contract validation annotation. Malformed, non-JSON, missing-value, and invalid
messages are yielded as annotated entries; they never terminate iteration by
themselves.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from confluent_kafka import Consumer, KafkaError, TopicPartition

from ai_factory_events.contract import Contract
from ai_factory_events.errors import ConfigurationError, EventSdkError
from ai_factory_events.publishing import (
    FACTORY_EVENTS_TOPIC,
    SMOKE_TOPIC,
    required_bootstrap_servers,
)
from ai_factory_events.validation import (
    ValidationIssue,
    parse_event_document,
    validate_event,
)

DEADLETTER_TOPIC = "ai-factory.deadletter.v1"
APPROVED_REPLAY_TOPICS = frozenset(
    {FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC, SMOKE_TOPIC}
)

DEFAULT_REPLAY_TIMEOUT_SECONDS = 10.0
REPLAY_SOCKET_TIMEOUT_MS = 5000


class EventReadError(EventSdkError):
    """Raised when finite replay cannot complete because of broker or client failure."""


@dataclass(frozen=True)
class ReplayValidation:
    """Contract-validation annotation for one replayed Kafka message."""

    status: str
    issues: tuple[ValidationIssue, ...]

    @property
    def failure_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues)


@dataclass(frozen=True)
class ReplayMessage:
    """One immutable replayed message with decoding and validation annotation."""

    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None
    headers: tuple[tuple[str, bytes | None], ...]
    timestamp_type: int | None
    timestamp_unix_ms: int | None
    timestamp_error: str | None
    document: Any | None
    decode_error: str | None
    validation: ReplayValidation

    @property
    def is_valid(self) -> bool:
        return self.validation.status == "valid"


@dataclass(frozen=True)
class ReplayPartitionPlan:
    """Finite beginning-to-current-end read plan for one assigned partition."""

    partition: int
    low_watermark: int
    high_watermark: int


ConsumerFactory = Callable[[list[str]], Consumer]


def _quiet_rdkafka_logger() -> logging.Logger:
    logger = logging.getLogger("ai_factory_events.rdkafka.replay")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def _create_replay_consumer(bootstrap_servers: Sequence[str]) -> Consumer:
    """Create a manually assigned finite replay consumer.

    The ephemeral ``group.id`` is present solely because confluent-kafka makes
    the configuration key mandatory. This object is never subscribed and never
    commits or stores offsets, so it creates no durable consumer-group position.
    """

    config = {
        "bootstrap.servers": ",".join(bootstrap_servers),
        "client.id": "ai-factory-events-replay",
        "group.id": f"ai-factory-events-replay-{uuid.uuid4().hex}",
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "allow.auto.create.topics": False,
        "auto.offset.reset": "earliest",
        "enable.partition.eof": True,
        "socket.timeout.ms": REPLAY_SOCKET_TIMEOUT_MS,
    }
    try:
        return Consumer(config, logger=_quiet_rdkafka_logger())
    except Exception as error:
        raise EventReadError(
            "cannot create Kafka replay consumer through configured bootstrap servers "
            f"{','.join(bootstrap_servers)}: {type(error).__name__}: {error}"
        ) from error


def _copy_headers(message: Any) -> tuple[tuple[str, bytes | None], ...]:
    copied: list[tuple[str, bytes | None]] = []
    for name, value in message.headers() or []:
        copied.append((str(name), bytes(value) if value is not None else None))
    return tuple(copied)


def _message_timestamp(message: Any) -> tuple[int | None, int | None, str | None]:
    try:
        timestamp_type, timestamp_value = message.timestamp()
    except Exception as error:
        return None, None, f"{type(error).__name__}: {error}"
    return timestamp_type, timestamp_value, None


def annotate_message(
    *,
    topic: str,
    partition: int,
    offset: int,
    key: bytes | None,
    value: bytes | None,
    headers: tuple[tuple[str, bytes | None], ...] = (),
    timestamp_type: int | None = None,
    timestamp_unix_ms: int | None = None,
    timestamp_error: str | None = None,
    contract: Contract | None = None,
) -> ReplayMessage:
    """Decode and contract-annotate one immutable Kafka message.

    This pure annotation boundary is offline-testable and performs no I/O.
    Even if validation itself encounters pathological input, annotation returns
    a ``validation-error`` entry rather than crashing replay.
    """

    if contract is None:
        contract = Contract.load()

    document: Any | None = None
    decode_error: str | None = None
    if value is None:
        decode_error = "Kafka message has no value to decode"
        issues = (
            ValidationIssue(
                "message-value-missing",
                "Kafka message has no value, so it cannot be a structured JSON event document",
            ),
        )
        validation = ReplayValidation("invalid", issues)
    else:
        try:
            document, parse_issue = parse_event_document(value)
            if parse_issue is not None:
                decode_error = parse_issue.message
        except Exception as error:
            # Extremely deeply nested or otherwise pathological byte input is
            # still just a message to annotate. Decoding must never terminate
            # finite replay; validation below is independently protected too.
            document = None
            decode_error = (
                f"message JSON decoding failed: {type(error).__name__}: {error}"
            )
        try:
            issues = tuple(validate_event(value, contract=contract))
            validation = ReplayValidation("valid" if not issues else "invalid", issues)
        except Exception as error:
            validation = ReplayValidation(
                "error",
                (
                    ValidationIssue(
                        "validation-error",
                        "contract validation itself failed for this message; replay continues: "
                        f"{type(error).__name__}: {error}",
                    ),
                ),
            )

    return ReplayMessage(
        topic=topic,
        partition=partition,
        offset=offset,
        key=key,
        value=value,
        headers=headers,
        timestamp_type=timestamp_type,
        timestamp_unix_ms=timestamp_unix_ms,
        timestamp_error=timestamp_error,
        document=document,
        decode_error=decode_error,
        validation=validation,
    )


def _replay_partition_plans(
    consumer: Consumer,
    *,
    topic: str,
    timeout_seconds: float,
) -> list[ReplayPartitionPlan]:
    """Resolve the finite beginning-to-current-end plan for every partition."""

    try:
        metadata = consumer.list_topics(topic=topic, timeout=timeout_seconds)
    except Exception as error:
        raise EventReadError(
            f"cannot fetch metadata for topic {topic!r}; the configured broker may be "
            f"unreachable or may have rejected the request: {type(error).__name__}: {error}"
        ) from error

    topic_metadata = metadata.topics.get(topic)
    if topic_metadata is None:
        raise EventReadError(f"approved factory topic {topic!r} is absent in broker metadata")
    if topic_metadata.error is not None:
        raise EventReadError(
            f"broker metadata for topic {topic!r} reports an error: {topic_metadata.error}"
        )
    partition_ids = sorted(topic_metadata.partitions.keys())
    if not partition_ids:
        raise EventReadError(f"approved factory topic {topic!r} has no partitions in broker metadata")

    plans: list[ReplayPartitionPlan] = []
    for partition in partition_ids:
        handle = TopicPartition(topic, partition)
        try:
            low, high = consumer.get_watermark_offsets(handle, timeout=timeout_seconds)
        except Exception as error:
            raise EventReadError(
                f"cannot fetch watermark offsets for {topic} partition {partition}: "
                f"{type(error).__name__}: {error}"
            ) from error
        if low is None or high is None or low < 0 or high < low:
            raise EventReadError(
                f"broker returned unusable watermark offsets for {topic} partition {partition}: "
                f"low={low!r}, high={high!r}"
            )
        plans.append(
            ReplayPartitionPlan(
                partition=partition,
                low_watermark=low,
                high_watermark=high,
            )
        )
    return plans


def partition_watermarks(
    topic: str = FACTORY_EVENTS_TOPIC,
    *,
    bootstrap_servers: Sequence[str] | None = None,
    timeout_seconds: float = DEFAULT_REPLAY_TIMEOUT_SECONDS,
    consumer_factory: ConsumerFactory | None = None,
) -> dict[int, tuple[int, int]]:
    """Metadata-only read of ``{partition: (low_watermark, high_watermark)}``.

    No message payload is consumed; this is the cheap retention-window probe a
    persistent projection uses to mark beyond-retention history honestly.
    """

    if topic not in APPROVED_REPLAY_TOPICS:
        raise ConfigurationError(
            f"disallowed replay topic {topic!r}: watermark inspection can read only approved "
            f"factory topics {sorted(APPROVED_REPLAY_TOPICS)}"
        )
    if bootstrap_servers is None:
        bootstrap_servers = required_bootstrap_servers()
    else:
        bootstrap_servers = list(bootstrap_servers)
    factory = consumer_factory or _create_replay_consumer
    consumer = factory(list(bootstrap_servers))
    try:
        plans = _replay_partition_plans(consumer, topic=topic, timeout_seconds=timeout_seconds)
        return {plan.partition: (plan.low_watermark, plan.high_watermark) for plan in plans}
    finally:
        try:
            consumer.close()
        except Exception:
            pass


def replay_events(
    topic: str = FACTORY_EVENTS_TOPIC,
    *,
    bootstrap_servers: Sequence[str] | None = None,
    timeout_seconds: float = DEFAULT_REPLAY_TIMEOUT_SECONDS,
    contract: Contract | None = None,
    consumer_factory: ConsumerFactory | None = None,
    start_offsets: dict[int, int] | None = None,
    observe_window: Callable[[dict[int, dict[str, int]]], None] | None = None,
) -> Iterator[ReplayMessage]:
    """Yield currently present messages in a topic, from the beginning or a checkpoint.

    Manual assignment starts every partition at its low watermark — or, when
    ``start_offsets`` is given, at ``max(low_watermark, start_offsets[partition])``
    for the partitions named there — and finishes at the high watermark captured
    when replay starts. The approved factory topics are single-partition in the
    current deployment, making yielded order exact Kafka log order. If a future
    deployment adds partitions, Kafka still has no cross-partition total order;
    this substrate then yields the client's finite manual-assignment arrival
    order and callers must not interpret that as a global log ordering.

    ``start_offsets`` expresses the *next unconsumed offset* per partition — the
    checkpoint semantics of a persistent projection. A requested start offset
    below the broker low watermark means checkpointed history has aged out of
    retention; the caller receives only what the broker still retains and must
    reconcile the gap honestly (the operational projection treats it as
    beyond-retention history, never as silently trusted truth).

    The generator owns and closes its consumer. It never subscribes, commits,
    or stores offsets. Broker/client failures raise ``EventReadError``;
    malformed message payloads do not.
    """

    if topic not in APPROVED_REPLAY_TOPICS:
        raise ConfigurationError(
            f"disallowed replay topic {topic!r}: replay can read only approved factory topics "
            f"{sorted(APPROVED_REPLAY_TOPICS)}"
        )
    if bootstrap_servers is None:
        bootstrap_servers = required_bootstrap_servers()
    else:
        bootstrap_servers = list(bootstrap_servers)
    if contract is None:
        contract = Contract.load()

    factory = consumer_factory or _create_replay_consumer
    consumer = factory(list(bootstrap_servers))
    effective_starts: dict[int, int] = {}
    low_watermarks: dict[int, int] = {}
    try:
        plans = _replay_partition_plans(
            consumer,
            topic=topic,
            timeout_seconds=timeout_seconds,
        )
        requested = dict(start_offsets or {})
        assignments = []
        for plan in plans:
            start = plan.low_watermark
            if plan.partition in requested:
                start = max(plan.low_watermark, int(requested[plan.partition]))
            if start < plan.high_watermark:
                assignments.append(TopicPartition(topic, plan.partition, start))
            # Even when nothing is consumed from this partition, the retention
            # window itself is evidence: expose where consumption would have
            # started and what the broker still retains.
            effective_starts[plan.partition] = start
            low_watermarks[plan.partition] = plan.low_watermark
        if observe_window is not None:
            observe_window(
                {
                    partition: {
                        "low_watermark": low_watermarks[partition],
                        "effective_start": effective_starts[partition],
                    }
                    for partition in effective_starts
                }
            )
        if not assignments:
            return

        try:
            consumer.assign(assignments)
        except Exception as error:
            raise EventReadError(
                f"cannot manually assign partitions for topic {topic!r}: "
                f"{type(error).__name__}: {error}"
            ) from error

        end_offsets = {plan.partition: plan.high_watermark for plan in plans}
        assigned_partitions = {handle.partition for handle in assignments}
        completed_partitions: set[int] = set()
        deadline = time.monotonic() + timeout_seconds

        while completed_partitions != assigned_partitions:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                incomplete = sorted(assigned_partitions - completed_partitions)
                raise EventReadError(
                    f"timed out after {timeout_seconds:.1f} seconds while replaying topic "
                    f"{topic!r} from the beginning; incomplete partition(s): {incomplete}"
                )
            try:
                message = consumer.poll(min(0.5, remaining))
            except Exception as error:
                raise EventReadError(
                    f"replay poll for topic {topic!r} failed: {type(error).__name__}: {error}"
                ) from error
            if message is None:
                continue

            message_error = message.error()
            if message_error is not None:
                if message_error.code() == KafkaError._PARTITION_EOF:
                    if message.partition() in assigned_partitions:
                        completed_partitions.add(message.partition())
                        continue
                raise EventReadError(
                    f"replay from topic {topic!r} failed at partition {message.partition()}, "
                    f"offset {message.offset()}: {message_error}"
                )

            if message.topic() != topic or message.partition() not in assigned_partitions:
                raise EventReadError(
                    "replay consumer received a message outside the manual assignment: "
                    f"topic={message.topic()!r}, partition={message.partition()}"
                )

            partition = message.partition()
            offset = message.offset()
            end_offset = end_offsets[partition]
            if offset < end_offset:
                timestamp_type, timestamp_value, timestamp_error = _message_timestamp(message)
                yield annotate_message(
                    topic=message.topic(),
                    partition=partition,
                    offset=offset,
                    key=bytes(message.key()) if message.key() is not None else None,
                    value=bytes(message.value()) if message.value() is not None else None,
                    headers=_copy_headers(message),
                    timestamp_type=timestamp_type,
                    timestamp_unix_ms=timestamp_value,
                    timestamp_error=timestamp_error,
                    contract=contract,
                )
            if offset + 1 >= end_offset:
                completed_partitions.add(partition)
    finally:
        try:
            consumer.close()
        except Exception:
            pass
