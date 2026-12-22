"""Disposable per-work-item projection derived from the factory event log.

The projection is a pure fold over validation-annotated replay messages plus a
full-rebuild SQLite materialization. SQLite is a disposable cache only: every
rebuild reads the complete log input, drops the prior projection tables, and
writes the newly derived state wholesale. There is no checkpoint, incremental
offset, consumer-group position, or other durable consumption state.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_factory_events.consumption import ReplayMessage

PITCH_APPROVED_TYPE = "ai_factory.pitch.approved.v1"
IMPLEMENTATION_COMPLETED_TYPE = "ai_factory.implementation.completed.v1"
AUDIT_COMPLETED_TYPE = "ai_factory.audit.completed.v1"
MERGE_COMPLETED_TYPE = "ai_factory.merge.completed.v1"
INTERVENTION_REQUESTED_TYPE = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED_TYPE = "ai_factory.human_intervention.resolved.v1"

STATE_APPROVED = "approved"
STATE_IMPLEMENTED = "implemented"
STATE_AUDIT_PASSED = "audit-passed"
STATE_AUDIT_REJECTED = "audit-rejected"
STATE_BLOCKED = "blocked"
STATE_MERGED = "merged"
STATE_ESCALATED = "escalated"
WORK_ITEM_STATES = frozenset(
    {
        STATE_APPROVED,
        STATE_IMPLEMENTED,
        STATE_AUDIT_PASSED,
        STATE_AUDIT_REJECTED,
        STATE_BLOCKED,
        STATE_MERGED,
        STATE_ESCALATED,
    }
)
KNOWN_PROJECTION_TYPES = frozenset(
    {PITCH_APPROVED_TYPE, IMPLEMENTATION_COMPLETED_TYPE, AUDIT_COMPLETED_TYPE, MERGE_COMPLETED_TYPE, INTERVENTION_REQUESTED_TYPE, INTERVENTION_RESOLVED_TYPE}
)

SCHEMA_VERSION = "mp18-work-projection-v2"


@dataclass(frozen=True)
class InvalidProjectionMessage:
    """Explicit surfacing of one invalid or malformed replayed message."""

    topic: str
    partition: int
    offset: int
    validation_status: str
    failure_codes: tuple[str, ...]
    decode_error: str | None
    event_type: str | None
    correlation_id: str | None


@dataclass(frozen=True)
class WorkItemState:
    """One derived work-item row."""

    correlation_id: str
    pitch_title: str | None
    state: str
    event_count: int
    last_event_time: str | None
    last_event_type: str | None
    valid_event_count: int
    invalid_event_count: int
    unknown_type_count: int


@dataclass(frozen=True)
class WorkProjection:
    """Complete deterministic projection result before or after materialization."""

    work_items: tuple[WorkItemState, ...]
    invalid_messages: tuple[InvalidProjectionMessage, ...]
    total_message_count: int
    malformed_message_count: int


@dataclass(frozen=True)
class _ChainEvent:
    sequence: int
    event_id: str | None
    correlation_id: str
    causation_id: str | None
    event_type: str | None
    event_time: str | None
    data: Any
    valid: bool


@dataclass
class _ChainAccumulator:
    events: list[_ChainEvent]

    @property
    def unknown_type_count(self) -> int:
        return sum(
            1
            for event in self.events
            if event.event_type is not None
            and event.event_type not in KNOWN_PROJECTION_TYPES
        )


def _valid_uuid_text(value: Any) -> bool:
    return _canonical_uuid_text(value) is not None


def _canonical_uuid_text(value: Any) -> str | None:
    """Return the canonical lowercase form of a UUID string, or None.

    UUID identity in this projection is semantic, aligned with the SDK
    validator's ``_same_uuid``: the contract accepts uppercase hex characters,
    so grouping and causal comparison must never depend on raw string casing.
    """

    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _same_uuid_value(left: Any, right: Any) -> bool:
    """Semantic UUID comparison aligned with validation._same_uuid.

    Returns False instead of raising when either side is missing or not a
    parseable UUID; contract-valid folded events always carry parseable UUIDs,
    but the fold never trusts input beyond what validation guarantees.
    """

    if not isinstance(left, str) or not isinstance(right, str):
        return False
    try:
        return uuid.UUID(left) == uuid.UUID(right)
    except (ValueError, AttributeError, TypeError):
        return False


def _document_string(document: dict[str, Any], name: str) -> str | None:
    value = document.get(name)
    return value if isinstance(value, str) else None


def _chain_event(
    document: dict[str, Any], *, sequence: int, valid: bool
) -> _ChainEvent | None:
    correlation_id = _document_string(document, "correlationid")
    if not _valid_uuid_text(correlation_id):
        return None
    assert correlation_id is not None
    return _ChainEvent(
        sequence=sequence,
        event_id=_document_string(document, "id"),
        correlation_id=correlation_id,
        causation_id=_document_string(document, "causationid"),
        event_type=_document_string(document, "type"),
        event_time=_document_string(document, "time"),
        data=document.get("data"),
        valid=valid,
    )


def _fold_chain(chain: _ChainAccumulator) -> WorkItemState | None:
    """Fold one chain causally, using only contract-valid state facts.

    A chain becomes a work item when it contains a contract-valid
    ``pitch.approved`` fact. The latest valid implementation fact in replay
    order supersedes all earlier implementation/audit state. Audits affect the
    state only when their ``causationid`` identifies that latest implementation
    event; audits of superseded implementations therefore fold away naturally
    in correction loops. Unknown event types never affect state.
    """

    valid_events = [event for event in chain.events if event.valid]
    pitch = next(
        (event for event in valid_events if event.event_type == PITCH_APPROVED_TYPE),
        None,
    )
    if pitch is None:
        return None

    pitch_title = None
    if isinstance(pitch.data, dict) and isinstance(pitch.data.get("title"), str):
        pitch_title = pitch.data["title"]

    implementations = [
        event
        for event in valid_events
        if event.event_type == IMPLEMENTATION_COMPLETED_TYPE
    ]
    state = STATE_APPROVED
    if implementations:
        latest_implementation = implementations[-1]
        outcome = (
            latest_implementation.data.get("outcome")
            if isinstance(latest_implementation.data, dict)
            else None
        )
        if outcome == "blocked":
            state = STATE_BLOCKED
        elif outcome == "completed":
            matching_audits = [
                event
                for event in valid_events
                if event.event_type == AUDIT_COMPLETED_TYPE
                and event.causation_id is not None
                and _same_uuid_value(
                    event.causation_id, latest_implementation.event_id
                )
            ]
            if not matching_audits:
                state = STATE_IMPLEMENTED
            else:
                verdict = (
                    matching_audits[-1].data.get("verdict")
                    if isinstance(matching_audits[-1].data, dict)
                    else None
                )
                if verdict == "pass":
                    state = STATE_AUDIT_PASSED
                elif verdict == "reject":
                    state = STATE_AUDIT_REJECTED
                else:
                    state = STATE_IMPLEMENTED

    # MP-18 terminal coherence: merge.completed is immutable integration
    # reality and dominates every earlier or spurious intermediate fact in the
    # same correlation chain. An unresolved intervention is terminal escalation
    # only while no resolution and no later lifecycle progress exist; after a
    # human resolution the underlying chain state becomes visible again.
    merges = [
        event
        for event in valid_events
        if event.event_type == MERGE_COMPLETED_TYPE
    ]
    if merges:
        state = STATE_MERGED
    else:
        interventions = [
            event
            for event in valid_events
            if event.event_type == INTERVENTION_REQUESTED_TYPE
        ]
        if interventions:
            latest_intervention = interventions[-1]
            resolutions = [
                event
                for event in valid_events
                if event.event_type == INTERVENTION_RESOLVED_TYPE
                and event.causation_id is not None
                and _same_uuid_value(event.causation_id, latest_intervention.event_id)
                and event.sequence > latest_intervention.sequence
            ]
            later_progress = [
                event
                for event in valid_events
                if event.event_type in {IMPLEMENTATION_COMPLETED_TYPE, AUDIT_COMPLETED_TYPE, MERGE_COMPLETED_TYPE}
                and event.sequence > latest_intervention.sequence
            ]
            if not resolutions and not later_progress:
                state = STATE_ESCALATED

    assert state in WORK_ITEM_STATES
    last_event = chain.events[-1]
    return WorkItemState(
        # The reported correlation id preserves the pitch envelope's original
        # text; grouping and sorting use the canonical semantic form instead.
        correlation_id=pitch.correlation_id,
        pitch_title=pitch_title,
        state=state,
        event_count=len(chain.events),
        last_event_time=last_event.event_time,
        last_event_type=last_event.event_type,
        valid_event_count=sum(1 for event in chain.events if event.valid),
        invalid_event_count=sum(1 for event in chain.events if not event.valid),
        unknown_type_count=chain.unknown_type_count,
    )


def derive_work_projection(messages: Iterable[ReplayMessage]) -> WorkProjection:
    """Derive all work-item states from validation-annotated replay messages.

    This is pure fold logic: it performs no I/O and its output depends only on
    the input sequence. Malformed messages and messages without a usable
    correlation id cannot be attributed to a chain, but they are never dropped
    silently: every non-valid validation annotation appears in
    ``invalid_messages``. Parseable messages with a usable correlation id are
    counted in that chain even when invalid or unknown to this projection;
    invalid messages still never mutate state.
    """

    chains: dict[str, _ChainAccumulator] = {}
    invalid_messages: list[InvalidProjectionMessage] = []
    total_count = 0
    malformed_count = 0

    for sequence, message in enumerate(messages):
        total_count += 1
        document = message.document if isinstance(message.document, dict) else None
        event_type = _document_string(document, "type") if document is not None else None
        correlation_id = (
            _document_string(document, "correlationid") if document is not None else None
        )
        attributed_correlation = _canonical_uuid_text(correlation_id)

        if message.decode_error is not None:
            malformed_count += 1
        if not message.is_valid:
            invalid_messages.append(
                InvalidProjectionMessage(
                    topic=message.topic,
                    partition=message.partition,
                    offset=message.offset,
                    validation_status=message.validation.status,
                    failure_codes=message.validation.failure_codes,
                    decode_error=message.decode_error,
                    event_type=event_type,
                    correlation_id=correlation_id,
                )
            )

        if document is None or attributed_correlation is None:
            continue
        chain_event = _chain_event(
            document,
            sequence=sequence,
            valid=message.is_valid,
        )
        if chain_event is None:
            continue
        chain = chains.setdefault(attributed_correlation, _ChainAccumulator([]))
        chain.events.append(chain_event)

    work_items: list[WorkItemState] = []
    for canonical_correlation in sorted(chains):
        folded = _fold_chain(chains[canonical_correlation])
        if folded is not None:
            work_items.append(folded)

    return WorkProjection(
        work_items=tuple(work_items),
        invalid_messages=tuple(invalid_messages),
        total_message_count=total_count,
        malformed_message_count=malformed_count,
    )


def _failure_codes_json(failure_codes: tuple[str, ...]) -> str:
    return json.dumps(list(failure_codes), separators=(",", ":"))


def materialize_work_projection(
    projection: WorkProjection, database_path: str | Path
) -> None:
    """Replace the disposable SQLite projection wholesale.

    Existing projection tables are dropped inside one transaction and recreated
    from the supplied complete fold result. No broker offset or consumption
    checkpoint is stored.
    """

    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.execute("DROP TABLE IF EXISTS work_items")
            connection.execute("DROP TABLE IF EXISTS invalid_messages")
            connection.execute("DROP TABLE IF EXISTS projection_metadata")
            connection.execute(
                """
                CREATE TABLE projection_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE work_items (
                    correlation_id TEXT PRIMARY KEY,
                    pitch_title TEXT,
                    state TEXT NOT NULL CHECK (
                        state IN (
                            'approved', 'implemented', 'audit-passed',
                            'audit-rejected', 'blocked', 'merged', 'escalated'
                        )
                    ),
                    event_count INTEGER NOT NULL CHECK (event_count >= 0),
                    last_event_time TEXT,
                    last_event_type TEXT,
                    valid_event_count INTEGER NOT NULL CHECK (valid_event_count >= 0),
                    invalid_event_count INTEGER NOT NULL CHECK (invalid_event_count >= 0),
                    unknown_type_count INTEGER NOT NULL CHECK (unknown_type_count >= 0)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE invalid_messages (
                    topic TEXT NOT NULL,
                    partition INTEGER NOT NULL,
                    offset INTEGER NOT NULL,
                    validation_status TEXT NOT NULL,
                    failure_codes_json TEXT NOT NULL,
                    decode_error TEXT,
                    event_type TEXT,
                    correlation_id TEXT,
                    PRIMARY KEY (topic, partition, offset)
                )
                """
            )
            connection.execute(
                "INSERT INTO projection_metadata (key, value) VALUES (?, ?)",
                ("schema_version", SCHEMA_VERSION),
            )
            connection.executemany(
                """
                INSERT INTO work_items (
                    correlation_id, pitch_title, state, event_count,
                    last_event_time, last_event_type, valid_event_count,
                    invalid_event_count, unknown_type_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        item.correlation_id,
                        item.pitch_title,
                        item.state,
                        item.event_count,
                        item.last_event_time,
                        item.last_event_type,
                        item.valid_event_count,
                        item.invalid_event_count,
                        item.unknown_type_count,
                    )
                    for item in projection.work_items
                ],
            )
            connection.executemany(
                """
                INSERT INTO invalid_messages (
                    topic, partition, offset, validation_status,
                    failure_codes_json, decode_error, event_type, correlation_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        invalid.topic,
                        invalid.partition,
                        invalid.offset,
                        invalid.validation_status,
                        _failure_codes_json(invalid.failure_codes),
                        invalid.decode_error,
                        invalid.event_type,
                        invalid.correlation_id,
                    )
                    for invalid in projection.invalid_messages
                ],
            )
    finally:
        connection.close()


def rebuild_work_projection(
    messages: Iterable[ReplayMessage], database_path: str | Path
) -> WorkProjection:
    """Fold the complete input and fully rebuild the disposable SQLite cache."""

    projection = derive_work_projection(messages)
    materialize_work_projection(projection, database_path)
    return projection


def read_work_item_rows(database_path: str | Path) -> list[dict[str, Any]]:
    """Read materialized work-item rows in deterministic correlation-id order."""

    connection = sqlite3.connect(database_path)
    try:
        rows = connection.execute(
            """
            SELECT correlation_id, pitch_title, state, event_count,
                   last_event_time, last_event_type, valid_event_count,
                   invalid_event_count, unknown_type_count
            FROM work_items
            ORDER BY correlation_id ASC
            """
        ).fetchall()
    finally:
        connection.close()
    return [
        {
            "correlationId": row[0],
            "pitchTitle": row[1],
            "state": row[2],
            "eventCount": row[3],
            "lastEventTime": row[4],
            "lastEventType": row[5],
            "validEventCount": row[6],
            "invalidEventCount": row[7],
            "unknownTypeCount": row[8],
        }
        for row in rows
    ]


def read_invalid_message_rows(database_path: str | Path) -> list[dict[str, Any]]:
    """Read explicit invalid/malformed message rows in deterministic log-position order."""

    connection = sqlite3.connect(database_path)
    try:
        rows = connection.execute(
            """
            SELECT topic, partition, offset, validation_status,
                   failure_codes_json, decode_error, event_type, correlation_id
            FROM invalid_messages
            ORDER BY topic ASC, partition ASC, offset ASC
            """
        ).fetchall()
    finally:
        connection.close()
    return [
        {
            "topic": row[0],
            "partition": row[1],
            "offset": row[2],
            "validationStatus": row[3],
            "failureCodes": json.loads(row[4]),
            "decodeError": row[5],
            "eventType": row[6],
            "correlationId": row[7],
        }
        for row in rows
    ]


def projection_content_snapshot(database_path: str | Path) -> str:
    """Return canonical JSON for content comparison, excluding SQLite file bytes."""

    snapshot = {
        "workItems": read_work_item_rows(database_path),
        "invalidMessages": read_invalid_message_rows(database_path),
    }
    return json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
