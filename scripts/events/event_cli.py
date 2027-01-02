#!/usr/bin/env python3
"""AI factory event CLI — domain-agnostic except for the MP-06 ``ingest`` command.

This is MP-04 operator tooling over the reusable ``ai_factory_events`` SDK.
It provides exactly these command families:

- ``validate``: offline validation of one complete event document;
- ``publish`` / ``publish-file``: validation-first publication through the
  SDK publisher;
- ``tail``: finite, read-only inspection of the last messages in an approved
  factory topic using manual partition assignment;
- ``query``: full read-only replay and disposable SQLite rebuild of the
  per-work-item projection;
- ``ingest``: MP-06 domain-specific submission of one approved pitch file to
  the ingestion API. Implementation and audit facts are published through the
  domain-agnostic ``publish``.

The validation, publication, ingestion, and tail commands intentionally know
nothing about individual event types or payload fixtures. Event type registration
and payload semantics come from the runtime contract loaded by the SDK. Only
``query`` contains the MP-07 work-projection state semantics. The ``tail`` read
path remains CLI-local inspection tooling, while ``query`` uses the SDK's
reusable finite replay substrate. Neither command subscribes, commits offsets,
or mutates broker state.
"""

from __future__ import annotations

import argparse
import http.client
import json
import logging
import math
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from confluent_kafka import Consumer, KafkaError, TopicPartition  # noqa: E402

from ai_factory_events import (  # noqa: E402
    ALLOWED_PUBLISH_TOPICS,
    DEFAULT_PUBLISH_TOPIC,
    FACTORY_EVENTS_TOPIC,
    SMOKE_TOPIC,
    Contract,
    EventPublishError,
    EventPublisher,
    EventReadError,
    EventValidationError,
    ValidationIssue,
    construct_event,
    replay_events,
    validate_event,
)
from ai_factory_events.work_projection import (  # noqa: E402
    read_invalid_message_rows,
    read_work_item_rows,
    rebuild_work_projection,
)
from ai_factory_events.operator_tools import (  # noqa: E402
    INTERVENTION_RESOLVED_TYPE,
    OperatorToolError,
    REDISPATCH_RESOLUTION,
    compose_intervention_resolution,
    find_open_interventions,
    lint_intake_payload,
    select_open_intervention,
)
from ai_factory_events.errors import ConfigurationError, ContractError  # noqa: E402
from ai_factory_events.publishing import (  # noqa: E402
    BOOTSTRAP_SERVERS_ENV,
    required_bootstrap_servers,
)

CLI_NAME = "event-cli"
CLI_SOURCE = "urn:ai-factory:producer:event-cli"
ACTOR_ENV = "AI_FACTORY_ACTOR"
ACTOR_URN_PREFIX = "urn:ai-factory:actor:"
DEADLETTER_TOPIC = "ai-factory.deadletter.v1"
APPROVED_READ_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, DEADLETTER_TOPIC, SMOKE_TOPIC})
APPROVED_PROJECTION_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC})
DEFAULT_PROJECTION_DATABASE = ".factory/projections/work-items.sqlite"

EXIT_VALIDATION_FAILED = 1
EXIT_USAGE_ERROR = 2
EXIT_CONFIGURATION_ERROR = 3
EXIT_BROKER_ERROR = 4
EXIT_INGESTION_UNREACHABLE = 5
EXIT_INGESTION_REJECTED = 6
EXIT_INTERNAL_ERROR = 70
EXIT_INTERRUPTED = 130

DEFAULT_PUBLISH_DELIVERY_TIMEOUT_MS = 5000
DEFAULT_TAIL_COUNT = 10
DEFAULT_TAIL_TIMEOUT_SECONDS = 10.0
TAIL_SOCKET_TIMEOUT_MS = 5000

INGESTION_ENDPOINT_PATH = "/v1/pitch-approvals"
DEFAULT_INGESTION_API_URL = "http://127.0.0.1:18080"
DEFAULT_INGEST_TIMEOUT_SECONDS = 15.0

TIMESTAMP_TYPE_NAMES = {
    0: "not-available",
    1: "create-time",
    2: "log-append-time",
}


class CliFailure(Exception):
    """A clear, expected CLI failure with a documented non-zero exit status."""

    def __init__(self, message: str, *, exit_code: int):
        super().__init__(message)
        self.exit_code = exit_code


class CliUsageFailure(CliFailure):
    """Invalid operator input or command-line input state."""

    def __init__(self, message: str):
        super().__init__(message, exit_code=EXIT_USAGE_ERROR)


class CliBrokerFailure(CliFailure):
    """A broker interaction that cannot be completed clearly."""

    def __init__(self, message: str):
        super().__init__(message, exit_code=EXIT_BROKER_ERROR)


class CliValidationFailure(Exception):
    """Contract validation failure before any publish attempt."""

    def __init__(self, *, command: str, target: str, issues: list[ValidationIssue]):
        self.command = command
        self.target = target
        self.issues = list(issues)
        super().__init__(
            "event validation failed: "
            + ", ".join(issue.code for issue in self.issues)
        )


class DuplicateObjectMember(ValueError):
    """Strict payload parse failure for a duplicate JSON object member."""

    def __init__(self, key: str):
        self.key = key
        super().__init__(f"duplicate JSON object member {key!r}")


@dataclass(frozen=True)
class PartitionTailPlan:
    """Finite read plan for one topic partition."""

    partition: int
    low_watermark: int
    high_watermark: int
    start_offset: int


@dataclass(frozen=True)
class FetchedMessage:
    """Immutable copy of one fetched Kafka message, independent of client objects."""

    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None
    headers: tuple[tuple[str, bytes | None], ...]
    timestamp_type: int | None
    timestamp_unix_ms: int | None
    timestamp_error: str | None = None


def safe_json_dumps(value: Any) -> str:
    """Serialize output as ASCII-only JSON, safe for control chars and surrogates."""

    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def write_json_line(value: Any) -> None:
    sys.stdout.write(safe_json_dumps(value) + "\n")


def stderr_safe(text: str) -> str:
    """Render arbitrary text without control or surrogate output on stderr."""

    rendered: list[str] = []
    for character in text:
        codepoint = ord(character)
        if (
            0x0000 <= codepoint <= 0x001F
            or 0x007F <= codepoint <= 0x009F
            or 0xD800 <= codepoint <= 0xDFFF
        ):
            rendered.append(f"\\u{codepoint:04x}")
        else:
            rendered.append(character)
    return "".join(rendered)


def print_error(message: str) -> None:
    print(f"{CLI_NAME}: error: {stderr_safe(message)}", file=sys.stderr)


def validation_payload(issues: list[ValidationIssue]) -> dict[str, Any]:
    return {
        "status": "valid" if not issues else "invalid",
        "failureCodes": [issue.code for issue in issues],
        "failures": [
            {"code": issue.code, "message": issue.message} for issue in issues
        ],
    }


def validation_failure_report(failure: CliValidationFailure) -> dict[str, Any]:
    report: dict[str, Any] = {
        "command": failure.command,
        "status": "invalid",
        "target": failure.target,
        "validation": validation_payload(failure.issues),
    }
    if failure.command in {"publish", "publish-file"}:
        report["published"] = False
    return report


def validation_summary(failure: CliValidationFailure) -> str:
    codes = ", ".join(issue.code for issue in failure.issues)
    first_messages = "; ".join(issue.message for issue in failure.issues[:3])
    if len(failure.issues) > 3:
        first_messages += f"; … {len(failure.issues) - 3} more"
    return (
        f"event validation failed for {failure.target}: {codes}. "
        f"{first_messages}"
    )


def read_file_bytes(path_text: str, *, description: str) -> bytes:
    path = Path(path_text)
    try:
        return path.read_bytes()
    except OSError as error:
        detail = error.strerror or str(error)
        raise CliUsageFailure(
            f"cannot read {description} file {path_text!r}: {detail}"
        ) from error


def reject_nonstandard_json_constant(constant: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant {constant} is not valid JSON")


def object_without_duplicate_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateObjectMember(key)
        result[key] = value
    return result


def parse_payload_file(raw: bytes, *, path_text: str) -> dict[str, Any]:
    """Parse a publish data file strictly as one duplicate-free JSON object."""

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CliUsageFailure(
            f"payload data file {path_text!r} is not valid UTF-8: {error}"
        ) from error

    try:
        document = json.loads(
            text,
            parse_constant=reject_nonstandard_json_constant,
            object_pairs_hook=object_without_duplicate_members,
        )
    except DuplicateObjectMember as error:
        raise CliValidationFailure(
            command="publish",
            target=path_text,
            issues=[
                ValidationIssue(
                    "duplicate-payload-member",
                    f"payload data file contains duplicate JSON object member {error.key!r}",
                )
            ],
        ) from error
    except json.JSONDecodeError as error:
        raise CliUsageFailure(
            f"payload data file {path_text!r} is not valid JSON at line "
            f"{error.lineno}, column {error.colno}: {error.msg}"
        ) from error
    except ValueError as error:
        raise CliUsageFailure(
            f"payload data file {path_text!r} is not valid strict JSON: {error}"
        ) from error

    if not isinstance(document, dict):
        raise CliValidationFailure(
            command="publish",
            target=path_text,
            issues=[
                ValidationIssue(
                    "data-not-object",
                    "payload data file must contain one JSON object because event data must be an object",
                )
            ],
        )
    return document


def contains_surrogate_code_point(value: str) -> bool:
    return any(0xD800 <= ord(character) <= 0xDFFF for character in value)


def resolve_actor_suffix(flag_value: str | None) -> tuple[str, str]:
    """Resolve the operator-supplied actor suffix and identify its source."""

    if flag_value is not None:
        suffix = flag_value
        origin = "--actor"
    else:
        suffix = os.environ.get(ACTOR_ENV)
        origin = ACTOR_ENV

    if suffix is None or suffix == "":
        raise CliUsageFailure(
            "missing actor identity: pass --actor <suffix> or set "
            f"{ACTOR_ENV}=<suffix>; there is no default actor identity"
        )
    if suffix.startswith(ACTOR_URN_PREFIX):
        raise CliUsageFailure(
            f"actor identity in {origin} must be only the suffix after "
            f"{ACTOR_URN_PREFIX}; do not pass the full URN"
        )
    if contains_surrogate_code_point(suffix):
        raise CliUsageFailure(
            f"actor identity in {origin} contains a surrogate code point; "
            "actor identity must be Unicode scalar text"
        )
    return suffix, origin


def causality_reference(args: argparse.Namespace) -> dict[str, str] | None:
    """Build the SDK causing-event reference from the paired causality flags.

    The two flags describe the direct causing event's position in the causal
    chain: ``correlationid`` is the chain root and ``id`` is the direct cause.
    SDK construction derives the new event's ``correlationid`` and
    ``causationid`` from that reference. Both values are required together
    because either one alone is insufficient to derive both relationships.
    """

    correlation_id = args.correlation_id
    causation_id = args.causation_id
    if correlation_id is None and causation_id is None:
        return None
    if correlation_id is None or causation_id is None:
        raise CliUsageFailure(
            "--correlation-id and --causation-id must be supplied together: "
            "correlation-id identifies the causal-chain root and causation-id "
            "identifies the direct causing event"
        )
    return {"id": causation_id, "correlationid": correlation_id}


def construct_cli_event(args: argparse.Namespace, data: dict[str, Any]) -> dict[str, Any]:
    actor_suffix, _origin = resolve_actor_suffix(args.actor)
    actor = ACTOR_URN_PREFIX + actor_suffix
    try:
        return construct_event(
            type=args.type,
            source=CLI_SOURCE,
            actor=actor,
            data=data,
            subject=args.subject,
            caused_by=causality_reference(args),
            id=args.id,
            time=args.time,
        )
    except ValueError as error:
        raise CliUsageFailure(f"cannot construct event from the supplied parts: {error}") from error


def validate_before_publish(
    document: Any, *, command: str, target: str, contract: Contract
) -> None:
    issues = validate_event(document, contract=contract)
    if issues:
        raise CliValidationFailure(command=command, target=target, issues=issues)


def publish_document(
    document: dict[str, Any] | bytes,
    *,
    topic: str,
    delivery_timeout_ms: int,
    contract: Contract,
) -> Any:
    try:
        with EventPublisher(
            topic=topic,
            delivery_timeout_ms=delivery_timeout_ms,
            contract=contract,
            client_id="ai-factory-event-cli-publisher",
        ) as publisher:
            return publisher.publish(document)
    except (ConfigurationError, EventValidationError, EventPublishError):
        raise
    except Exception as error:
        raise CliBrokerFailure(
            f"publisher setup or broker interaction failed: {type(error).__name__}: {error}"
        ) from error


def command_validate(args: argparse.Namespace) -> int:
    target = args.file
    raw = read_file_bytes(target, description="event")
    contract = Contract.load()
    issues = validate_event(raw, contract=contract)
    report = {
        "command": "validate",
        "status": "valid" if not issues else "invalid",
        "target": target,
        "validation": validation_payload(issues),
    }
    write_json_line(report)
    if issues:
        print_error(validation_summary(CliValidationFailure(command="validate", target=target, issues=issues)))
        return EXIT_VALIDATION_FAILED
    return 0


INTAKE_SUBMITTED_TYPE = "ai_factory.intake.submitted.v1"
REACTOR_RELEASED_INTAKE_NOTE = (
    "direct publication of ai_factory.intake.submitted.v1 is not an intake path: it bypasses "
    "reactor registration, so the work would run with zero dependency management and zero "
    "per-target-repository concurrency enforcement. The single enforced entry is reactor "
    "registration — use 'factory pitch submit <file>' (or reactor-cli register). The reactor "
    "itself publishes intake.submitted after release selection."
)


def reject_direct_intake_publication(event_type: Any, *, command: str) -> None:
    """Fail closed on direct intake submission publication.

    The reactor is the only legitimate producer of intake.submitted facts,
    causally downstream of a release. Every other publication bypasses
    dependency and concurrency enforcement entirely; it must be a loud usage
    error at the entry point, never a silent bus fact.
    """

    if event_type == INTAKE_SUBMITTED_TYPE:
        raise CliUsageFailure(f"{command}: {REACTOR_RELEASED_INTAKE_NOTE}")


def command_publish(args: argparse.Namespace) -> int:
    data = parse_payload_file(
        read_file_bytes(args.data_file, description="payload data"),
        path_text=args.data_file,
    )
    reject_direct_intake_publication(args.type, command="publish")
    event = construct_cli_event(args, data)
    contract = Contract.load()
    validate_before_publish(event, command="publish", target=args.data_file, contract=contract)

    delivery = publish_document(
        event,
        topic=args.topic,
        delivery_timeout_ms=args.delivery_timeout_ms,
        contract=contract,
    )
    write_json_line(
        {
            "command": "publish",
            "status": "published",
            "delivery": {
                "topic": delivery.topic,
                "partition": delivery.partition,
                "offset": delivery.offset,
            },
            "event": event,
        }
    )
    return 0


def parse_valid_json_for_metadata(raw: bytes) -> Any:
    """Parse an already validated document for success metadata."""

    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def command_publish_file(args: argparse.Namespace) -> int:
    target = args.file
    raw = read_file_bytes(target, description="event")
    parsed = parse_valid_json_for_metadata(raw)
    if isinstance(parsed, dict):
        reject_direct_intake_publication(parsed.get("type"), command="publish-file")
    contract = Contract.load()
    validate_before_publish(raw, command="publish-file", target=target, contract=contract)

    delivery = publish_document(
        raw,
        topic=args.topic,
        delivery_timeout_ms=args.delivery_timeout_ms,
        contract=contract,
    )
    write_json_line(
        {
            "command": "publish-file",
            "status": "published",
            "target": target,
            "delivery": {
                "topic": delivery.topic,
                "partition": delivery.partition,
                "offset": delivery.offset,
            },
            "event": parse_valid_json_for_metadata(raw),
        }
    )
    return 0


def quiet_tail_logger() -> logging.Logger:
    logger = logging.getLogger("ai_factory_event_cli.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def create_tail_consumer(bootstrap_servers: list[str]) -> Consumer:
    """Create a finite manually assigned consumer.

    confluent-kafka requires a ``group.id`` configuration value even when the
    consumer is manually assigned and never subscribes. The value here is a
    fresh ephemeral identifier on every invocation; the CLI never subscribes,
    never commits offsets, and never stores offsets, so no durable consumer
    group state or consumption position is created or mutated.
    """

    config = {
        "bootstrap.servers": ",".join(bootstrap_servers),
        "client.id": "ai-factory-event-cli-tail",
        "group.id": f"ai-factory-event-cli-tail-{uuid.uuid4().hex}",
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "allow.auto.create.topics": False,
        "auto.offset.reset": "earliest",
        "enable.partition.eof": True,
        "socket.timeout.ms": TAIL_SOCKET_TIMEOUT_MS,
    }
    try:
        return Consumer(config, logger=quiet_tail_logger())
    except Exception as error:
        raise CliBrokerFailure(
            f"cannot create Kafka consumer through configured bootstrap servers "
            f"{','.join(bootstrap_servers)}: {type(error).__name__}: {error}"
        ) from error


def tail_partition_plans(
    consumer: Consumer, *, topic: str, count: int, timeout_seconds: float
) -> list[PartitionTailPlan]:
    try:
        metadata = consumer.list_topics(topic=topic, timeout=timeout_seconds)
    except Exception as error:
        raise CliBrokerFailure(
            f"cannot fetch metadata for topic {topic!r}; the configured broker may be "
            f"unreachable or may have rejected the request: {type(error).__name__}: {error}"
        ) from error

    topic_metadata = metadata.topics.get(topic)
    if topic_metadata is None:
        raise CliBrokerFailure(f"required factory topic {topic!r} is absent in broker metadata")
    if topic_metadata.error is not None:
        raise CliBrokerFailure(
            f"broker metadata for topic {topic!r} reports an error: {topic_metadata.error}"
        )
    partition_ids = sorted(topic_metadata.partitions.keys())
    if not partition_ids:
        raise CliBrokerFailure(f"factory topic {topic!r} has no partitions in broker metadata")

    plans: list[PartitionTailPlan] = []
    for partition in partition_ids:
        handle = TopicPartition(topic, partition)
        try:
            low, high = consumer.get_watermark_offsets(handle, timeout=timeout_seconds)
        except Exception as error:
            raise CliBrokerFailure(
                f"cannot fetch watermark offsets for {topic} partition {partition}: "
                f"{type(error).__name__}: {error}"
            ) from error
        if low is None or high is None or low < 0 or high < low:
            raise CliBrokerFailure(
                f"broker returned unusable watermark offsets for {topic} partition {partition}: "
                f"low={low!r}, high={high!r}"
            )
        plans.append(
            PartitionTailPlan(
                partition=partition,
                low_watermark=low,
                high_watermark=high,
                start_offset=max(low, high - count),
            )
        )
    return plans


def copy_headers(message: Any) -> tuple[tuple[str, bytes | None], ...]:
    copied: list[tuple[str, bytes | None]] = []
    for name, value in message.headers() or []:
        copied.append((str(name), bytes(value) if value is not None else None))
    return tuple(copied)


def message_timestamp(message: Any) -> tuple[int | None, int | None, str | None]:
    try:
        timestamp_type, timestamp_value = message.timestamp()
    except Exception as error:
        return None, None, f"{type(error).__name__}: {error}"
    return timestamp_type, timestamp_value, None


def fetch_tail_records(
    consumer: Consumer,
    *,
    topic: str,
    plans: list[PartitionTailPlan],
    timeout_seconds: float,
) -> list[FetchedMessage]:
    assignments = [
        TopicPartition(topic, plan.partition, plan.start_offset)
        for plan in plans
        if plan.start_offset < plan.high_watermark
    ]
    if not assignments:
        return []

    try:
        consumer.assign(assignments)
    except Exception as error:
        raise CliBrokerFailure(
            f"cannot manually assign partitions for topic {topic!r}: "
            f"{type(error).__name__}: {error}"
        ) from error

    end_offsets = {plan.partition: plan.high_watermark for plan in plans}
    assigned_partitions = {handle.partition for handle in assignments}
    completed_partitions: set[int] = set()
    records: list[FetchedMessage] = []
    deadline = time.monotonic() + timeout_seconds

    while completed_partitions != assigned_partitions:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            incomplete = sorted(assigned_partitions - completed_partitions)
            raise CliBrokerFailure(
                f"timed out after {timeout_seconds:.1f} seconds while reading the finite tail "
                f"of topic {topic!r}; incomplete partition(s): {incomplete}"
            )
        try:
            message = consumer.poll(min(0.5, remaining))
        except Exception as error:
            raise CliBrokerFailure(
                f"consume poll for topic {topic!r} failed: {type(error).__name__}: {error}"
            ) from error
        if message is None:
            continue

        message_error = message.error()
        if message_error is not None:
            if message_error.code() == KafkaError._PARTITION_EOF:
                if message.partition() in assigned_partitions:
                    completed_partitions.add(message.partition())
                    continue
            raise CliBrokerFailure(
                f"consume from topic {topic!r} failed at partition {message.partition()}, "
                f"offset {message.offset()}: {message_error}"
            )

        if message.topic() != topic or message.partition() not in assigned_partitions:
            raise CliBrokerFailure(
                f"consumer received a message outside the manual assignment: "
                f"topic={message.topic()!r}, partition={message.partition()}"
            )

        timestamp_type, timestamp_value, timestamp_error = message_timestamp(message)
        partition = message.partition()
        offset = message.offset()
        end_offset = end_offsets[partition]
        if offset < end_offset:
            records.append(
                FetchedMessage(
                    topic=message.topic(),
                    partition=partition,
                    offset=offset,
                    key=bytes(message.key()) if message.key() is not None else None,
                    value=bytes(message.value()) if message.value() is not None else None,
                    headers=copy_headers(message),
                    timestamp_type=timestamp_type,
                    timestamp_unix_ms=timestamp_value,
                    timestamp_error=timestamp_error,
                )
            )
        if offset + 1 >= end_offset:
            completed_partitions.add(partition)

    return records


def tail_record_sort_key(record: FetchedMessage) -> tuple[int, int, int, int]:
    timestamp = record.timestamp_unix_ms
    has_timestamp = isinstance(timestamp, int) and timestamp >= 0
    return (
        1 if has_timestamp else 0,
        timestamp if has_timestamp else -1,
        record.partition,
        record.offset,
    )


def select_tail_records(records: list[FetchedMessage], count: int) -> list[FetchedMessage]:
    newest_first = sorted(records, key=tail_record_sort_key, reverse=True)
    selected = newest_first[:count]
    return sorted(selected, key=tail_record_sort_key)


def bytes_display(value: bytes | None) -> dict[str, Any] | None:
    if value is None:
        return None
    try:
        decoded = value.decode("utf-8")
    except UnicodeDecodeError as error:
        return {
            "encoding": "hex",
            "hex": value.hex(),
            "lengthBytes": len(value),
            "utf8Error": str(error),
        }
    return {"encoding": "utf-8", "value": decoded, "lengthBytes": len(value)}


def parse_json_value_for_display(raw: bytes) -> tuple[Any | None, dict[str, Any] | None]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        return None, {
            "error": f"message value is not valid UTF-8: {error}",
            "raw": bytes_display(raw),
        }
    try:
        document = json.loads(text, parse_constant=reject_nonstandard_json_constant)
    except json.JSONDecodeError as error:
        return None, {
            "error": (
                f"message value is not valid JSON at line {error.lineno}, "
                f"column {error.colno}: {error.msg}"
            ),
            "raw": bytes_display(raw),
        }
    except ValueError as error:
        return None, {
            "error": f"message value is not valid strict JSON: {error}",
            "raw": bytes_display(raw),
        }
    except Exception as error:
        # Pathological input (for example extreme nesting) must never make
        # read-only inspection crash. Validation is annotated separately; this
        # fallback preserves the raw value for operator inspection.
        return None, {
            "error": f"message JSON decoding failed: {type(error).__name__}: {error}",
            "raw": bytes_display(raw),
        }
    return document, None


def decoded_event_display(document: Any) -> dict[str, Any]:
    if isinstance(document, dict):
        return {
            "document": document,
            "envelope": {key: value for key, value in document.items() if key != "data"},
            "dataPresent": "data" in document,
            "data": document.get("data"),
        }
    return {
        "document": document,
        "envelope": None,
        "dataPresent": False,
        "data": None,
    }


def validate_message_for_display(raw: bytes | None, contract: Contract) -> dict[str, Any]:
    if raw is None:
        issue = ValidationIssue(
            "message-value-missing",
            "Kafka message has no value, so it cannot be a structured JSON event document",
        )
        return validation_payload([issue])
    try:
        return validation_payload(validate_event(raw, contract=contract))
    except Exception as error:
        return {
            "status": "error",
            "failureCodes": ["validation-error"],
            "failures": [
                {
                    "code": "validation-error",
                    "message": (
                        "contract validation itself failed for this message; "
                        f"inspection continues: {type(error).__name__}: {error}"
                    ),
                }
            ],
        }


def render_tail_record(record: FetchedMessage, contract: Contract) -> dict[str, Any]:
    raw = record.value
    validation = validate_message_for_display(raw, contract)
    document = None
    decode_error = None
    if raw is not None:
        document, decode_error = parse_json_value_for_display(raw)
    else:
        decode_error = {
            "error": "Kafka message has no value to decode",
            "raw": None,
        }

    timestamp_type_name = (
        TIMESTAMP_TYPE_NAMES.get(record.timestamp_type, "unknown")
        if record.timestamp_type is not None
        else "unavailable"
    )
    timestamp: dict[str, Any] = {
        "type": timestamp_type_name,
        "unixMilliseconds": record.timestamp_unix_ms,
    }
    if record.timestamp_error is not None:
        timestamp["error"] = record.timestamp_error

    rendered: dict[str, Any] = {
        "kind": "factory-topic-message",
        "topic": record.topic,
        "partition": record.partition,
        "offset": record.offset,
        "timestamp": timestamp,
        "key": bytes_display(record.key),
        "headers": [
            {"name": name, "value": bytes_display(value)}
            for name, value in record.headers
        ],
        "validation": validation,
        "decoded": decoded_event_display(document) if decode_error is None else None,
    }
    if decode_error is not None:
        rendered["decodeError"] = decode_error
    return rendered


def command_tail(args: argparse.Namespace) -> int:
    topic = args.topic
    if topic not in APPROVED_READ_TOPICS:
        raise CliUsageFailure(
            f"disallowed topic {topic!r}: tail can read only approved factory topics "
            f"{sorted(APPROVED_READ_TOPICS)}"
        )

    contract = Contract.load()
    bootstrap_servers = required_bootstrap_servers()
    consumer = create_tail_consumer(bootstrap_servers)
    try:
        plans = tail_partition_plans(
            consumer,
            topic=topic,
            count=args.count,
            timeout_seconds=args.timeout_seconds,
        )
        records = fetch_tail_records(
            consumer,
            topic=topic,
            plans=plans,
            timeout_seconds=args.timeout_seconds,
        )
    finally:
        try:
            consumer.close()
        except Exception:
            pass

    for record in select_tail_records(records, args.count):
        write_json_line(render_tail_record(record, contract))
    return 0


def command_query(args: argparse.Namespace) -> int:
    """Replay one projection-approved topic, rebuild SQLite, and print JSON Lines.

    Output order is deterministic for a fixed log: work-item rows are ordered
    by correlation id and the final invalid-message summary orders positions by
    topic/partition/offset. Invalid input does not make a successful rebuild a
    failed command; it is explicit machine-readable output instead.
    """

    topic = args.topic
    if topic not in APPROVED_PROJECTION_TOPICS:
        raise CliUsageFailure(
            f"disallowed projection topic {topic!r}: query can project only "
            f"{sorted(APPROVED_PROJECTION_TOPICS)}; the deadletter topic is not projected"
        )
    if not isinstance(args.database, str) or not args.database.strip():
        raise CliUsageFailure(
            f"--database must be a non-empty SQLite file path, got {args.database!r}"
        )

    contract = Contract.load()
    bootstrap_servers = required_bootstrap_servers()
    messages = list(
        replay_events(
            topic,
            bootstrap_servers=bootstrap_servers,
            timeout_seconds=args.timeout_seconds,
            contract=contract,
        )
    )
    rebuild_work_projection(messages, args.database)

    work_item_rows = read_work_item_rows(args.database)
    for row in work_item_rows:
        write_json_line({"kind": "work-item", "command": "query", **row})

    invalid_rows = read_invalid_message_rows(args.database)
    malformed_count = sum(1 for row in invalid_rows if row["decodeError"] is not None)
    write_json_line(
        {
            "kind": "invalid-message-summary",
            "command": "query",
            "topic": topic,
            "database": str(args.database),
            "totalInvalidMessageCount": len(invalid_rows),
            "malformedMessageCount": malformed_count,
            "invalidMessages": invalid_rows,
        }
    )
    return 0


def read_pitch_file_text(path_text: str) -> str:
    """Read the approved pitch file as UTF-8 text or fail as a usage error."""

    raw = read_file_bytes(path_text, description="pitch")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CliUsageFailure(
            f"pitch file {path_text!r} is not valid UTF-8: {error}"
        ) from error


class IngestionApiUnreachable(Exception):
    """The ingestion API cannot be reached, or the request could not be sent."""


class IngestionApiAmbiguousResponse(Exception):
    """The response was malformed or dropped after the request was sent."""


def post_ingestion_request(
    api_url: str, body: bytes, *, timeout_seconds: float
) -> tuple[int, bytes]:
    """POST one ingestion request body and return (HTTP status, response body).

    This is the single network seam of the ingest command. Offline tests
    replace it; it is never retried because ingestion is not idempotent-safe
    to retry blindly: a lost response after a successful publish must never
    trigger a silent duplicate write.
    """

    request = urllib.request.Request(
        api_url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read()
        except Exception:
            return error.code, b""
    except http.client.ImproperConnectionState as error:
        # These client-state failures mean the request was not sent normally.
        # They are not response data and therefore remain in the unreachable /
        # not-answered classification rather than the ambiguous-after-send one.
        raise IngestionApiUnreachable(
            f"ingestion API at {api_url} could not be sent the request: "
            f"{type(error).__name__}: {error}"
        ) from error
    except http.client.HTTPException as error:
        # BadStatusLine, IncompleteRead, RemoteDisconnected, and peer malformed
        # response failures arise after the request bytes were handed to the
        # server. At that point ingestion may already have succeeded even
        # though the acknowledgment cannot be interpreted.
        raise IngestionApiAmbiguousResponse(
            f"ingestion API at {api_url} returned a malformed or incomplete "
            f"HTTP response after the request was sent: {type(error).__name__}: {error}"
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise IngestionApiUnreachable(
            f"ingestion API at {api_url} is unreachable or did not answer in time: "
            f"{type(error).__name__}: {error}"
        ) from error


def ingestion_api_endpoint(api_url: str) -> str:
    if not isinstance(api_url, str) or not api_url.startswith(("http://", "https://")):
        raise CliUsageFailure(
            f"--api-url must be an explicit http(s) URL, got {api_url!r}"
        )
    return api_url.rstrip("/") + INGESTION_ENDPOINT_PATH


def ingest_rejection_report(
    *, target: str, status: int, response_document: Any
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "command": "ingest",
        "status": "rejected",
        "target": target,
        "published": False,
        "httpStatus": status,
    }
    if isinstance(response_document, dict):
        error = response_document.get("error")
        if isinstance(error, dict) and isinstance(error.get("code"), str):
            report["errorCode"] = error["code"]
            report["errorMessage"] = error.get("message")
        validation = response_document.get("validation")
        if isinstance(validation, dict):
            report["validation"] = validation
    return report


def ingest_rejection_summary(report: dict[str, Any]) -> str:
    parts = [
        f"ingestion API rejected the pitch submission with HTTP {report['httpStatus']}"
    ]
    if report.get("errorCode"):
        parts.append(f"error code {report['errorCode']}")
    validation = report.get("validation")
    if isinstance(validation, dict) and validation.get("failureCodes"):
        parts.append(
            "validation failure codes: " + ", ".join(str(c) for c in validation["failureCodes"])
        )
    if not report.get("errorCode") and not validation:
        parts.append("response body was not the machine-readable API failure shape")
    parts.append("nothing was published by this command")
    return "; ".join(parts)


def command_ingest(args: argparse.Namespace) -> int:
    """Submit one approved pitch file to the ingestion API.

    This MP-06 ingestion command fails closed: an unreachable API, a rejection
    response, a missing actor identity, or an unreadable pitch file all produce
    clear non-zero exits, and success is reported only from the API's own
    acknowledged-publish response.
    """

    target = args.pitch_file
    actor_suffix, _origin = resolve_actor_suffix(args.actor)
    pitch_text = read_pitch_file_text(target)
    endpoint = ingestion_api_endpoint(args.api_url)

    body = json.dumps(
        {"actor": actor_suffix, "title": args.title, "pitch_text": pitch_text},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    try:
        status, response_body = post_ingestion_request(
            endpoint, body, timeout_seconds=args.timeout_seconds
        )
    except IngestionApiUnreachable as error:
        print_error(str(error))
        return EXIT_INGESTION_UNREACHABLE
    except IngestionApiAmbiguousResponse as error:
        print_error(
            f"{error}; the pitch may or may not be ingested — "
            "inspect the bus with tail before retrying"
        )
        return EXIT_INGESTION_REJECTED

    try:
        response_document = json.loads(response_body.decode("utf-8"))
    except Exception:
        response_document = None

    if status != 201:
        report = ingest_rejection_report(
            target=target, status=status, response_document=response_document
        )
        write_json_line(report)
        print_error(ingest_rejection_summary(report))
        return EXIT_INGESTION_REJECTED

    event = response_document.get("event") if isinstance(response_document, dict) else None
    if (
        not isinstance(response_document, dict)
        or response_document.get("published") is not True
        or not isinstance(event, dict)
        or not isinstance(event.get("id"), str)
        or not isinstance(event.get("correlationid"), str)
    ):
        print_error(
            "ingestion API answered HTTP 201 but the response is not the documented "
            "acknowledged-publish shape; the pitch may or may not be ingested — "
            "inspect the bus with tail before retrying"
        )
        return EXIT_INGESTION_REJECTED

    write_json_line(
        {
            "command": "ingest",
            "status": "published",
            "target": target,
            "published": True,
            "event": {
                "id": event["id"],
                "correlationid": event["correlationid"],
                "type": event.get("type"),
                "actor": event.get("actor"),
            },
            "delivery": response_document.get("delivery"),
        }
    )
    return 0


def load_projection_events(database: str, timeout_seconds: float) -> list[dict[str, Any]]:
    """Catch up the operational projection and load its fact envelopes."""

    from ai_factory_events.operational import load_facts, update_projection

    update_projection(database, replay_kwargs={"timeout_seconds": timeout_seconds})
    return [dict(event) for event in load_facts(database)]


def command_resolve_intervention(args: argparse.Namespace) -> int:
    """List open interventions or publish a correct resolution for one.

    Listing and causal-reference derivation are entirely bus-derived: the
    operator never transcribes request, correlation, or causation UUIDs.
    """

    contract = Contract.load()
    try:
        events = load_projection_events(args.database, args.timeout_seconds)
    except Exception as error:
        raise CliBrokerFailure(
            f"cannot update the operational projection from the bus: "
            f"{type(error).__name__}: {error}"
        ) from error
    open_interventions = find_open_interventions(events)

    if args.resolve is None:
        write_json_line(
            {
                "command": "resolve-intervention",
                "status": "listed",
                "openInterventionCount": len(open_interventions),
                "openInterventions": open_interventions,
            }
        )
        return 0

    try:
        request = select_open_intervention(open_interventions, args.resolve)
    except OperatorToolError as error:
        raise CliUsageFailure(str(error)) from error

    if args.redispatch:
        resolution = REDISPATCH_RESOLUTION
    elif args.resolution is not None:
        resolution = args.resolution
    else:
        raise CliUsageFailure(
            "--resolve requires either --resolution '<text>' or the --redispatch "
            "flag (which uses the standard re-dispatch resolution statement)"
        )

    actor_suffix, _origin = resolve_actor_suffix(args.actor)
    actor = ACTOR_URN_PREFIX + actor_suffix
    try:
        event = compose_intervention_resolution(
            request, resolution=resolution, actor=actor, source=CLI_SOURCE
        )
    except OperatorToolError as error:
        raise CliUsageFailure(str(error)) from error

    validate_before_publish(
        event, command="resolve-intervention", target=args.resolve, contract=contract
    )
    delivery = publish_document(
        event,
        topic=args.topic,
        delivery_timeout_ms=args.delivery_timeout_ms,
        contract=contract,
    )
    write_json_line(
        {
            "command": "resolve-intervention",
            "status": "published",
            "requestId": request["request_id"],
            "resolution": event["data"]["resolution"],
            "delivery": {
                "topic": delivery.topic,
                "partition": delivery.partition,
                "offset": delivery.offset,
            },
            "event": event,
        }
    )
    return 0


def command_lint_intake(args: argparse.Namespace) -> int:
    """Run the gatekeeper's deterministic intake checks locally before publishing."""

    data = parse_payload_file(
        read_file_bytes(args.data_file, description="payload data"),
        path_text=args.data_file,
    )
    contract = Contract.load()
    try:
        report = lint_intake_payload(
            data,
            contract=contract,
            repo_root=Path(args.repo_root) if args.repo_root else None,
        )
    except OperatorToolError as error:
        raise CliUsageFailure(str(error)) from error

    passed = not report["hard_failures"]
    output = {
        "command": "lint-intake",
        "status": "pass" if passed else "fail",
        "target": args.data_file,
        **report,
    }
    write_json_line(output)
    if not passed:
        print_error(
            f"intake lint failed for {args.data_file}: "
            + "; ".join(str(failure) for failure in report["hard_failures"][:5])
        )
        return EXIT_VALIDATION_FAILED
    return 0


def positive_integer(value: str) -> int:
    try:
        parsed = int(value, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {value!r}") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {value!r}")
    return parsed


def positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected a positive number of seconds, got {value!r}") from error
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError(f"expected a positive finite number of seconds, got {value!r}")
    return parsed


def add_publish_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--topic",
        choices=sorted(ALLOWED_PUBLISH_TOPICS),
        default=DEFAULT_PUBLISH_TOPIC,
        help=(
            "publish target topic (default: %(default)s; choose "
            f"{SMOKE_TOPIC} explicitly for non-operational integration testing)"
        ),
    )
    parser.add_argument(
        "--delivery-timeout-ms",
        type=positive_integer,
        default=DEFAULT_PUBLISH_DELIVERY_TIMEOUT_MS,
        help=(
            "Kafka delivery timeout in milliseconds (default: %(default)s; "
            "the SDK adds a short flush margin while waiting for acknowledgment)"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=CLI_NAME,
        description=(
            "Validate, publish, inspect, and project AI factory events. Publication "
            "always validates through the SDK before any broker write."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser(
        "validate",
        help="validate one complete event document offline",
    )
    validate_parser.add_argument("file", help="path to the complete JSON event document")
    validate_parser.set_defaults(handler=command_validate)

    publish_parser = subparsers.add_parser(
        "publish",
        help="construct an event from parts, validate it, and publish it",
    )
    publish_parser.add_argument(
        "--type",
        required=True,
        help="factory event type ai_factory.<domain>.<fact>.v<major>",
    )
    publish_parser.add_argument(
        "--data-file",
        required=True,
        help="path to a JSON object containing the event payload data",
    )
    publish_parser.add_argument(
        "--actor",
        help=(
            "actor identity suffix (without urn:ai-factory:actor:); overrides "
            f"{ACTOR_ENV}"
        ),
    )
    publish_parser.add_argument(
        "--correlation-id",
        help="UUID of the causal-chain root; must be paired with --causation-id",
    )
    publish_parser.add_argument(
        "--causation-id",
        help="UUID of the direct causing event; must be paired with --correlation-id",
    )
    publish_parser.add_argument(
        "--id",
        help="deterministic event id override (UUID), primarily for tests/evidence",
    )
    publish_parser.add_argument(
        "--time",
        help="deterministic canonical UTC time override, for example 2026-01-02T03:04:05Z",
    )
    publish_parser.add_argument("--subject", help="optional CloudEvents subject")
    add_publish_options(publish_parser)
    publish_parser.set_defaults(handler=command_publish)

    publish_file_parser = subparsers.add_parser(
        "publish-file",
        help="validate and publish one complete pre-built event document",
    )
    publish_file_parser.add_argument("file", help="path to the complete JSON event document")
    add_publish_options(publish_file_parser)
    publish_file_parser.set_defaults(handler=command_publish_file)

    tail_parser = subparsers.add_parser(
        "tail",
        help="print the finite tail of an approved factory topic as JSON Lines",
    )
    tail_parser.add_argument(
        "topic",
        help=f"approved factory topic to inspect: {', '.join(sorted(APPROVED_READ_TOPICS))}",
    )
    tail_parser.add_argument(
        "-n",
        "--count",
        type=positive_integer,
        default=DEFAULT_TAIL_COUNT,
        help="maximum number of newest messages to print (default: %(default)s)",
    )
    tail_parser.add_argument(
        "--timeout-seconds",
        type=positive_float,
        default=DEFAULT_TAIL_TIMEOUT_SECONDS,
        help="finite broker metadata/read timeout in seconds (default: %(default)s)",
    )
    tail_parser.set_defaults(handler=command_tail)

    query_parser = subparsers.add_parser(
        "query",
        help="fully rebuild and print the disposable per-work-item projection as JSON Lines",
    )
    query_parser.add_argument(
        "topic",
        nargs="?",
        default=FACTORY_EVENTS_TOPIC,
        help=(
            "projection topic (default: %(default)s; approved choices: "
            f"{', '.join(sorted(APPROVED_PROJECTION_TOPICS))})"
        ),
    )
    query_parser.add_argument(
        "--database",
        default=DEFAULT_PROJECTION_DATABASE,
        help=(
            "disposable SQLite projection path, fully replaced on every run "
            "(default: %(default)s)"
        ),
    )
    query_parser.add_argument(
        "--timeout-seconds",
        type=positive_float,
        default=DEFAULT_TAIL_TIMEOUT_SECONDS,
        help="finite broker metadata/replay timeout in seconds (default: %(default)s)",
    )
    query_parser.set_defaults(handler=command_query)

    intervention_parser = subparsers.add_parser(
        "resolve-intervention",
        help=(
            "list open human interventions, or publish a correct resolution "
            "for one with bus-derived correlation and causation ids"
        ),
    )
    intervention_parser.add_argument(
        "--database",
        default=".factory/projections/operational.sqlite",
        help=(
            "operational projection SQLite path used to derive open interventions "
            "(default: %(default)s)"
        ),
    )
    intervention_parser.add_argument(
        "--timeout-seconds",
        type=positive_float,
        default=DEFAULT_TAIL_TIMEOUT_SECONDS,
        help="finite broker replay timeout in seconds (default: %(default)s)",
    )
    intervention_parser.add_argument(
        "--resolve",
        metavar="REQUEST_UUID",
        help="publish a resolution for the open intervention request with this id",
    )
    intervention_parser.add_argument(
        "--resolution",
        help="resolution statement text (required with --resolve unless --redispatch)",
    )
    intervention_parser.add_argument(
        "--redispatch",
        action="store_true",
        help=(
            "use the standard re-dispatch resolution statement "
            f"({REDISPATCH_RESOLUTION!r})"
        ),
    )
    intervention_parser.add_argument(
        "--actor",
        help=(
            "actor identity suffix (without urn:ai-factory:actor:); overrides "
            f"{ACTOR_ENV}"
        ),
    )
    add_publish_options(intervention_parser)
    intervention_parser.set_defaults(handler=command_resolve_intervention)

    lint_parser = subparsers.add_parser(
        "lint-intake",
        help=(
            "run the gatekeeper's deterministic intake checks locally against "
            "an intake payload file before publishing it"
        ),
    )
    lint_parser.add_argument(
        "--data-file",
        required=True,
        help="path to the intake payload JSON object (same format as publish --data-file)",
    )
    lint_parser.add_argument(
        "--repo-root",
        help=(
            "reuse an existing checkout of the target repository instead of "
            "cloning shallowly (the checkout must be at the base branch state)"
        ),
    )
    lint_parser.set_defaults(handler=command_lint_intake)

    ingest_parser = subparsers.add_parser(
        "ingest",
        help="submit one approved pitch file to the ingestion API (MP-06)",
    )
    ingest_parser.add_argument(
        "--pitch-file",
        required=True,
        help="path to the approved pitch file; its complete UTF-8 text becomes pitch_text",
    )
    ingest_parser.add_argument(
        "--title",
        required=True,
        help="human-readable pitch title",
    )
    ingest_parser.add_argument(
        "--api-url",
        default=DEFAULT_INGESTION_API_URL,
        help=(
            "ingestion API base URL (default: %(default)s); the command posts to "
            f"<api-url>{INGESTION_ENDPOINT_PATH}"
        ),
    )
    ingest_parser.add_argument(
        "--actor",
        help=(
            "actor identity suffix (without urn:ai-factory:actor:); overrides "
            f"{ACTOR_ENV}"
        ),
    )
    ingest_parser.add_argument(
        "--timeout-seconds",
        type=positive_float,
        default=DEFAULT_INGEST_TIMEOUT_SECONDS,
        help="HTTP request timeout in seconds (default: %(default)s)",
    )
    ingest_parser.set_defaults(handler=command_ingest)

    return parser


def command_target(args: argparse.Namespace) -> str:
    if getattr(args, "command", None) == "publish":
        return args.data_file
    return getattr(args, "file", getattr(args, "topic", "<command>"))


def surrogate_argv_index(argv: list[str]) -> int | None:
    """Return the zero-based argv index containing a surrogate, if any.

    Undecodable bytes in process arguments arrive through surrogateescape.
    They cannot be represented honestly in URLs, JSON request bodies, or the
    CLI's machine-readable output, so every command rejects them uniformly as
    operator input errors before touching files, brokers, or the network.
    """

    for index, argument in enumerate(argv):
        if contains_surrogate_code_point(argument):
            return index
    return None


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    surrogate_index = surrogate_argv_index(effective_argv)
    if surrogate_index is not None:
        print_error(
            f"command-line argument {surrogate_index + 1} contains a surrogate "
            "code point; CLI arguments must be Unicode scalar text"
        )
        return EXIT_USAGE_ERROR
    args = parser.parse_args(effective_argv)
    try:
        return args.handler(args)
    except CliValidationFailure as failure:
        write_json_line(validation_failure_report(failure))
        print_error(validation_summary(failure))
        return EXIT_VALIDATION_FAILED
    except EventValidationError as error:
        failure = CliValidationFailure(
            command=args.command,
            target=command_target(args),
            issues=list(error.issues),
        )
        write_json_line(validation_failure_report(failure))
        print_error(validation_summary(failure))
        return EXIT_VALIDATION_FAILED
    except ConfigurationError as error:
        print_error(str(error))
        return EXIT_CONFIGURATION_ERROR
    except ContractError as error:
        print_error(str(error))
        return EXIT_CONFIGURATION_ERROR
    except EventPublishError as error:
        print_error(str(error))
        return EXIT_BROKER_ERROR
    except EventReadError as error:
        print_error(str(error))
        return EXIT_BROKER_ERROR
    except CliFailure as error:
        print_error(str(error))
        return error.exit_code
    except KeyboardInterrupt:
        print_error("interrupted by operator")
        return EXIT_INTERRUPTED
    except Exception as error:
        print_error(
            f"unexpected internal failure: {type(error).__name__}: {error}"
        )
        return EXIT_INTERNAL_ERROR


if __name__ == "__main__":
    sys.exit(main())
