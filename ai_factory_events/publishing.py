"""Publication of factory events to the Kafka-compatible broker.

Publish semantics are fixed by the approved MP-03 contract:

- publish always validates first; a validation failure raises
  ``EventValidationError`` before anything is written to any topic, and there
  is no bypass;
- the Kafka mapping is structured CloudEvents JSON: the complete structured
  JSON document is the message value encoded as UTF-8, the message key is
  exactly the event ``correlationid``, and the ``content-type`` header is
  exactly ``application/cloudevents+json; charset=UTF-8``;
- the producer is configured explicitly with ``enable.idempotence=true``,
  ``acks=all``, ``allow.auto.create.topics=false``, and an explicit
  ``delivery.timeout.ms``; retries are client-level only, inside the delivery
  timeout, and the SDK implements no application-level retry loop;
- publish returns success only after broker acknowledgment and exposes the
  delivery metadata (topic, partition, offset); every other outcome is an
  explicit ``EventPublishError`` — never a silent success;
- publish can only target approved factory topics: the operational default
  ``ai-factory.events.v1`` or ``ai-factory.smoke.v1`` for integration
  evidence. No other topic is ever accepted.

Broker bootstrap configuration is explicit through the
``AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS`` environment variable. There is no
default bootstrap URL.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from confluent_kafka import Producer

from ai_factory_events.contract import Contract
from ai_factory_events.errors import (
    ConfigurationError,
    EventPublishError,
    EventValidationError,
)
from ai_factory_events.serialization import serialize_event
from ai_factory_events.validation import parse_event_document, validate_event

BOOTSTRAP_SERVERS_ENV = "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"

FACTORY_EVENTS_TOPIC = "ai-factory.events.v1"
SMOKE_TOPIC = "ai-factory.smoke.v1"

#: The only topics the SDK may ever publish to. The dead-letter topic is
#: deliberately excluded: dead-lettering is a consumer-side concern that does
#: not exist yet, and nothing in this SDK may write to it.
ALLOWED_PUBLISH_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC})
DEFAULT_PUBLISH_TOPIC = FACTORY_EVENTS_TOPIC

CONTENT_TYPE_HEADER = "content-type"
CONTENT_TYPE_VALUE = "application/cloudevents+json; charset=UTF-8"

DEFAULT_DELIVERY_TIMEOUT_MS = 120000
_FLUSH_TIMEOUT_MARGIN_SECONDS = 5.0
DEFAULT_CLIENT_ID = "ai-factory-events-sdk-publisher"

_BOOTSTRAP_SERVER_PATTERN = re.compile(r"^(?:\[[^\]]+\]|[^:/]+):(\d+)$")


def rdkafka_logger() -> logging.Logger:
    """Named logger for librdkafka client diagnostics.

    Client-level connection diagnostics are routed to the named logger
    ``ai_factory_events.rdkafka`` instead of raw stderr so embedding
    applications control their visibility. Delivery failures are always
    reported through ``EventPublishError`` regardless of logging
    configuration, so silencing diagnostics never hides a publish outcome.
    """
    logger = logging.getLogger("ai_factory_events.rdkafka")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    logger.propagate = False
    return logger


def validate_bootstrap_server(server: str) -> None:
    """Validate one bootstrap server entry, raising ConfigurationError when malformed."""
    if "://" in server:
        raise ConfigurationError(
            f'Invalid bootstrap server "{server}": use host:port without a URL scheme.'
        )
    if any(character.isspace() for character in server):
        raise ConfigurationError(
            f'Invalid bootstrap server "{server}": whitespace is not allowed.'
        )
    match = _BOOTSTRAP_SERVER_PATTERN.match(server)
    if match is None:
        raise ConfigurationError(f'Invalid bootstrap server "{server}": expected host:port.')
    port = int(match.group(1))
    if port < 1 or port > 65535:
        raise ConfigurationError(
            f'Invalid bootstrap server "{server}": port must be between 1 and 65535.'
        )


def required_bootstrap_servers() -> list[str]:
    """Resolve the mandatory explicit bootstrap server configuration.

    Raises ``ConfigurationError`` when the environment variable is missing,
    empty, or malformed. There is no default bootstrap URL.
    """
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


@dataclass(frozen=True)
class DeliveryMetadata:
    """Broker acknowledgment metadata for one published event."""

    topic: str
    partition: int
    offset: int


class EventPublisher:
    """Validating publisher for factory events.

    The publisher holds one producer instance configured with the mandatory
    explicit reliability posture. Construction fails fast with
    ``ConfigurationError`` when broker configuration is missing or malformed,
    or when the target topic is not an approved publishable factory topic.
    """

    def __init__(
        self,
        *,
        topic: str = DEFAULT_PUBLISH_TOPIC,
        delivery_timeout_ms: int = DEFAULT_DELIVERY_TIMEOUT_MS,
        contract: Contract | None = None,
        client_id: str = DEFAULT_CLIENT_ID,
    ):
        if topic not in ALLOWED_PUBLISH_TOPICS:
            raise ConfigurationError(
                f"Refusing to create a publisher for topic {topic!r}: publish can only target "
                f"approved factory topics {sorted(ALLOWED_PUBLISH_TOPICS)}. The operational "
                f"default is {DEFAULT_PUBLISH_TOPIC}; {SMOKE_TOPIC} is reserved for integration evidence."
            )
        if not isinstance(delivery_timeout_ms, int) or delivery_timeout_ms <= 0:
            raise ConfigurationError(
                f"delivery_timeout_ms must be a positive integer of milliseconds, got {delivery_timeout_ms!r}"
            )

        bootstrap_servers = required_bootstrap_servers()
        self._topic = topic
        self._bootstrap_servers = bootstrap_servers
        self._delivery_timeout_ms = delivery_timeout_ms
        self._contract = contract if contract is not None else Contract.load()

        # Explicit mandatory producer configuration. Idempotence requires
        # acks=all and client-level retries; delivery.timeout.ms bounds the
        # client-level retry behavior explicitly. No transaction configuration
        # is present: Kafka transactions are outside the SDK scope.
        self._producer_config: dict[str, Any] = {
            "bootstrap.servers": ",".join(bootstrap_servers),
            "client.id": client_id,
            "enable.idempotence": True,
            "acks": "all",
            "allow.auto.create.topics": False,
            "delivery.timeout.ms": delivery_timeout_ms,
        }
        self._producer = Producer(self._producer_config, logger=rdkafka_logger())

    @property
    def topic(self) -> str:
        return self._topic

    @property
    def bootstrap_servers(self) -> list[str]:
        return list(self._bootstrap_servers)

    @property
    def producer_config(self) -> dict[str, Any]:
        """The exact producer configuration dictionary passed to the Kafka client."""
        return dict(self._producer_config)

    def publish(self, event: dict[str, Any] | str | bytes) -> DeliveryMetadata:
        """Validate and publish one event, returning broker delivery metadata.

        Validation always runs first. A validation failure raises
        ``EventValidationError`` with machine-readable failure codes before
        anything is written to any topic. Success is returned only after the
        broker acknowledges the write; any other outcome raises
        ``EventPublishError``.

        The event is normally the dict produced by ``construct_event``. Raw
        JSON text (``str``/``bytes``) is also accepted: it is parsed strictly
        first, so duplicate-member detection applies exactly as in
        ``validate_event``, and the deterministic serialization of the parsed
        document is what gets published.
        """
        if isinstance(event, (str, bytes)):
            parsed, parse_issue = parse_event_document(event)
            if parse_issue is not None:
                raise EventValidationError([parse_issue])
            event = parsed

        issues = validate_event(event, contract=self._contract)
        if issues:
            raise EventValidationError(issues)

        value = serialize_event(event)
        key = event["correlationid"].encode("utf-8")
        headers = {CONTENT_TYPE_HEADER: CONTENT_TYPE_VALUE}

        delivery_reports: list[tuple[Any, Any]] = []

        def on_delivery(error: Any, message: Any) -> None:
            delivery_reports.append((error, message))

        try:
            self._producer.produce(
                topic=self._topic,
                key=key,
                value=value,
                headers=headers,
                on_delivery=on_delivery,
            )
        except Exception as error:
            raise EventPublishError(
                f"Local produce of event {event.get('id')!r} to topic {self._topic} failed "
                f"before any broker interaction: {type(error).__name__}: {error}"
            ) from error

        flush_timeout_seconds = self._delivery_timeout_ms / 1000.0 + _FLUSH_TIMEOUT_MARGIN_SECONDS
        remaining = self._producer.flush(flush_timeout_seconds)

        if not delivery_reports:
            raise EventPublishError(
                f"Timed out after {flush_timeout_seconds:.1f} seconds waiting for broker "
                f"acknowledgment of event {event.get('id')!r} to topic {self._topic} "
                f"(delivery.timeout.ms={self._delivery_timeout_ms}); the producer queue still "
                f"contains {remaining} message(s). The publish outcome is unknown and must be "
                "treated as a failure."
            )

        delivery_error, delivery_message = delivery_reports[0]
        if delivery_error is not None:
            raise EventPublishError(
                f"Broker delivery of event {event.get('id')!r} to topic {self._topic} failed: "
                f"{delivery_error}"
            )

        return DeliveryMetadata(
            topic=delivery_message.topic(),
            partition=delivery_message.partition(),
            offset=delivery_message.offset(),
        )

    def close(self) -> None:
        """Best-effort short flush for clean shutdown.

        Because publish is synchronous and waits for broker acknowledgment,
        a successful publish leaves nothing pending in the producer queue.
        """
        try:
            self._producer.flush(1.0)
        except Exception:
            pass

    def __enter__(self) -> EventPublisher:
        return self

    def __exit__(self, *_exc_info: Any) -> None:
        self.close()
