"""AI factory event SDK: construct, validate, publish, and finitely replay.

This package is the reusable Python SDK/core for factory events. Its public
API covers these capability groups:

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
  serialization that publish transmits;
- **replay**: ``replay_events`` performs finite manual-assignment replay of an
  approved factory topic from the beginning and annotates every message with
  contract validation status. It deliberately exposes no subscription,
  consumer-group position, offset-commit, or actor-oriented consumption API;
- **project**: ``derive_work_projection`` and ``rebuild_work_projection`` implement
  the MP-07 disposable per-work-item state projection over annotated replay
  messages.
"""

from ai_factory_events.construction import (
    construct_event,
    canonical_utc_now,
    format_canonical_utc,
)
from ai_factory_events.contract import Contract
from ai_factory_events.consumption import (
    APPROVED_REPLAY_TOPICS,
    DEADLETTER_TOPIC,
    EventReadError,
    ReplayMessage,
    ReplayValidation,
    annotate_message,
    replay_events,
)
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
from ai_factory_events.operational import (
    ChainView,
    ProjectionDivergenceError,
    ProjectionStatus,
    connect as connect_operational_projection,
    get_chain,
    in_flight,
    query_range,
    rebuild_projection,
    status as operational_projection_status,
    topology,
    update_projection,
)
from ai_factory_events.operator_tools import (  # noqa: F401
    INTERVENTION_REQUESTED_TYPE,
    INTERVENTION_RESOLVED_TYPE,
    INTAKE_SUBMITTED_TYPE,
    REDISPATCH_RESOLUTION,
    OperatorToolError,
    compose_intervention_resolution,
    find_open_interventions,
    intake_payload_schema_issues,
    lint_intake_payload,
    select_open_intervention,
)
from ai_factory_events.work_projection import (
    WORK_ITEM_STATES,
    WorkItemState,
    WorkProjection,
    derive_work_projection,
    materialize_work_projection,
    projection_content_snapshot,
    rebuild_work_projection,
)

__all__ = [
    "ALLOWED_PUBLISH_TOPICS",
    "APPROVED_REPLAY_TOPICS",
    "CONTENT_TYPE_VALUE",
    "ConfigurationError",
    "Contract",
    "ContractError",
    "DEFAULT_PUBLISH_TOPIC",
    "DEADLETTER_TOPIC",
    "DeliveryMetadata",
    "EventPublishError",
    "EventPublisher",
    "EventReadError",
    "EventSdkError",
    "EventValidationError",
    "FACTORY_EVENTS_TOPIC",
    "ReplayMessage",
    "ReplayValidation",
    "SMOKE_TOPIC",
    "ValidationIssue",
    "WORK_ITEM_STATES",
    "WorkItemState",
    "WorkProjection",
    "INTERVENTION_REQUESTED_TYPE",
    "INTERVENTION_RESOLVED_TYPE",
    "INTAKE_SUBMITTED_TYPE",
    "OperatorToolError",
    "REDISPATCH_RESOLUTION",
    "compose_intervention_resolution",
    "find_open_interventions",
    "intake_payload_schema_issues",
    "lint_intake_payload",
    "select_open_intervention",
    "ChainView",
    "ProjectionDivergenceError",
    "ProjectionStatus",
    "canonical_utc_now",
    "construct_event",
    "format_canonical_utc",
    "annotate_message",
    "connect_operational_projection",
    "derive_work_projection",
    "get_chain",
    "in_flight",
    "materialize_work_projection",
    "operational_projection_status",
    "projection_content_snapshot",
    "query_range",
    "rebuild_projection",
    "rebuild_work_projection",
    "replay_events",
    "serialize_event",
    "topology",
    "update_projection",
    "validate_event",
]
