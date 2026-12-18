"""AI factory event SDK: construct, validate, publish.

This package is the reusable Python SDK/core for factory events. Its public
API covers exactly three capability groups:

- **construct**: ``construct_event`` builds envelope-correct events with
  generated or explicitly overridden ``id``/``time``/``specversion`` and
  derived correlation semantics;
- **validate**: ``validate_event`` enforces the MP-02 event contract loaded
  at runtime from `contracts/events/`, returning machine-readable failure
  codes with human-readable reasons;
- **publish**: ``EventPublisher`` always validates first and then publishes
  structured CloudEvents JSON to approved factory topics with an explicit
  reliability posture, returning broker delivery metadata only after broker
  acknowledgment. ``serialize_event`` exposes the deterministic byte
  serialization that publish transmits.

The SDK deliberately exposes no consumer, subscription, or deserialization
API.
"""

from ai_factory_events.construction import (
    construct_event,
    canonical_utc_now,
    format_canonical_utc,
)
from ai_factory_events.contract import Contract
from ai_factory_events.errors import (
    ConfigurationError,
    ContractError,
    EventPublishError,
    EventSdkError,
    EventValidationError,
)
from ai_factory_events.publishing import (
    ALLOWED_PUBLISH_TOPICS,
    CONTENT_TYPE_VALUE,
    DEFAULT_PUBLISH_TOPIC,
    FACTORY_EVENTS_TOPIC,
    SMOKE_TOPIC,
    DeliveryMetadata,
    EventPublisher,
)
from ai_factory_events.serialization import serialize_event
from ai_factory_events.validation import ValidationIssue, validate_event

__all__ = [
    "ALLOWED_PUBLISH_TOPICS",
    "CONTENT_TYPE_VALUE",
    "ConfigurationError",
    "Contract",
    "ContractError",
    "DEFAULT_PUBLISH_TOPIC",
    "DeliveryMetadata",
    "EventPublishError",
    "EventPublisher",
    "EventSdkError",
    "EventValidationError",
    "FACTORY_EVENTS_TOPIC",
    "SMOKE_TOPIC",
    "ValidationIssue",
    "canonical_utc_now",
    "construct_event",
    "format_canonical_utc",
    "serialize_event",
    "validate_event",
]
