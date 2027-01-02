"""Operator verb implementations for the AI factory.

Structured-data core: no printing, no argument parsing, no process exits.
Every write verb supports ``dry_run=True``, in which case the event is fully
constructed and contract-validated but never published — the result carries
``published: false`` and the validated event instead of broker delivery
metadata.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ai_factory_ops import monitoring

from ai_factory_events import (
    Contract,
    EventPublishError,
    EventPublisher,
    EventValidationError,
    construct_event,
    validate_event,
)
from ai_factory_events.consumption import replay_events
from ai_factory_events.errors import ConfigurationError, ContractError, EventSdkError
from ai_factory_events.operational import (
    DEFAULT_DATABASE,
    TERMINAL_STATES,
    chain_state,
    chain_view,
    get_chain,
    group_events,
    load_facts,
    update_projection,
)
from ai_factory_events.publishing import DEFAULT_PUBLISH_TOPIC

INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED = "ai_factory.human_intervention.resolved.v1"
CANCELLATION_REQUESTED = "ai_factory.work_cancellation.requested.v1"
MERGE_COMPLETED_V2 = "ai_factory.merge.completed.v2"
PITCH_APPROVED = "ai_factory.pitch.approved.v1"

OPERATOR_SOURCE = "urn:ai-factory:producer:factory-cli"
OPERATOR_ACTOR_PREFIX = "urn:ai-factory:actor:operator."
DEFAULT_OPERATOR_ACTOR = "urn:ai-factory:actor:operator.human"

SCHEMA_VERSION = 1


class OpsError(Exception):
    """Base class for expected, structured operator-SDK failures."""


class OpsUsageError(OpsError):
    """Invalid operator input (bad identifier, unreadable file, unknown intervention)."""


class OpsConfigurationError(OpsError):
    """Missing or invalid environment/broker configuration."""


class OpsBrokerError(OpsError):
    """Broker interaction failure."""


class OpsValidationFailure(OpsError):
    """A constructed event failed contract validation before any broker write."""

    def __init__(self, issues: list[Any]):
        self.issues = [
            {"code": issue.code, "message": issue.message} for issue in issues
        ]
        super().__init__(
            "constructed event failed contract validation: "
            + "; ".join(f"{i['code']}: {i['message']}" for i in self.issues[:3])
        )


def _actor_urn(actor: str | None) -> str:
    """Normalize an operator identity into a full operator actor URN."""

    if actor is None or not str(actor).strip():
        return DEFAULT_OPERATOR_ACTOR
    actor = str(actor).strip()
    if actor.startswith("urn:ai-factory:actor:"):
        return actor
    if actor.startswith("operator."):
        return OPERATOR_ACTOR_PREFIX + actor[len("operator."):]
    return OPERATOR_ACTOR_PREFIX + actor


def _publish_event(
    event: dict[str, Any],
    *,
    dry_run: bool,
    topic: str = DEFAULT_PUBLISH_TOPIC,
    delivery_timeout_ms: int = 5000,
    contract: Contract | None = None,
) -> dict[str, Any]:
    """Validate-first publication shared by every write verb.

    Validation always precedes publisher construction, so a validation failure
    never touches broker configuration or the broker. In dry-run mode the
    validated event is returned without any broker write.
    """

    loaded_contract = contract if contract is not None else Contract.load()
    issues = validate_event(event, contract=loaded_contract)
    if issues:
        raise OpsValidationFailure(list(issues))

    result: dict[str, Any] = {
        "published": False,
        "dry_run": bool(dry_run),
        "event": {
            "id": event["id"],
            "correlationid": event["correlationid"],
            "type": event["type"],
            "actor": event.get("actor"),
            "causationid": event.get("causationid"),
        },
        "validation": {"status": "valid", "failure_count": 0},
    }
    if dry_run:
        return result

    try:
        with EventPublisher(
            topic=topic,
            delivery_timeout_ms=delivery_timeout_ms,
            contract=loaded_contract,
            client_id="ai-factory-ops-publisher",
        ) as publisher:
            delivery = publisher.publish(event)
    except ConfigurationError as error:
        raise OpsConfigurationError(str(error)) from error
    except EventValidationError as error:  # defensive: publish revalidates
        raise OpsValidationFailure(list(error.issues)) from error
    except EventPublishError as error:
        raise OpsBrokerError(str(error)) from error

    result["published"] = True
    result["delivery"] = {
        "topic": delivery.topic,
        "partition": delivery.partition,
        "offset": delivery.offset,
    }
    return result


def _catch_up_projection(database: str, timeout_seconds: float) -> None:
    try:
        update_projection(
            database,
            replay_kwargs={"timeout_seconds": timeout_seconds},
        )
    except ConfigurationError as error:
        raise OpsConfigurationError(str(error)) from error
    except EventSdkError as error:
        raise OpsBrokerError(str(error)) from error


# ---------------------------------------------------------------------------
# Read verbs
# ---------------------------------------------------------------------------


def chain_phase(events: list[dict[str, Any]]) -> str:
    """Phase label derived from the most advanced bus fact type present.

    Ordered most-terminal first; only facts already emitted today are folded —
    no invented semantics. Chains whose evidence matches nothing degrade to
    ``unknown`` rather than blocking the board.
    """

    types = {str(e.get("type") or "") for e in events}
    for prefix, phase in (
        ("ai_factory.merge.completed.", "merge"),
        ("ai_factory.work_cancellation.applied.", "cancelled"),
        ("ai_factory.audit.completed.", "audit"),
        ("ai_factory.implementation.completed.", "implementation"),
        ("ai_factory.intake.verdict_recorded.", "intake-verdict"),
        ("ai_factory.reactor.work_released.", "reactor-release"),
        ("ai_factory.pitch.approved.", "pitch-approved"),
        ("ai_factory.intake.submitted.", "submitted"),
    ):
        if any(t.startswith(prefix) for t in types):
            return phase
    return "unknown"


def _chain_title(events: list[dict[str, Any]]) -> str | None:
    """Human-readable chain title from intake/pitch facts, when present."""

    for event in events:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        for key in ("title", "submission_title"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _concise_chain_row(correlation_id: str, state: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    times = sorted(str(e.get("time") or "") for e in events)
    return {
        "correlation_id": correlation_id,
        "state": state,
        "title": _chain_title(events),
        "phase": chain_phase(events),
        "last_time": times[-1] if times else None,
    }


#: Type prefixes whose correlation chains are machinery self-observation rather
#: than work. Liveness heartbeats are perpetual liveness evidence, never live
#: work. Provisioner chains are control-plane convergence evidence: reconcile
#: passes close themselves (started/completed), and actor/instance declaration
#: chains record one-time permanent-actor custody facts — no completion fact
#: for them exists in the contract, so without this fold they would sit on the
#: live board forever exactly like the dead-chain defect this surface fixes.
_NOISE_TYPE_PREFIXES = (
    "ai_factory.liveness.",
    "ai_factory.provisioner.",
)


def _is_noise_chain(events: list[dict[str, Any]]) -> bool:
    """True when every fact of a chain is machinery self-observation noise.

    Work chains that merely contain a provisioner fact among work facts are
    not noise; only chains composed entirely of liveness/provisioner types
    are folded off the default live-work board. Nothing is hidden: noise
    chains remain visible through ``include_terminal`` history.
    """

    return all(
        str(e.get("type") or "").startswith(_NOISE_TYPE_PREFIXES) for e in events
    ) if events else False


def factory_status(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    include_board: bool = False,
    include_terminal: bool = False,
    full: bool = False,
    stall_threshold_seconds: float = monitoring.DEFAULT_STALL_THRESHOLD_SECONDS,
    actor_stale_seconds: float = monitoring.DEFAULT_ACTOR_STALE_SECONDS,
) -> dict[str, Any]:
    """Exception-first attention check: the canonical monitoring question.

    Default output answers "does anything require my attention right now?"
    in bounded JSON: pending human interventions, stalled in-flight chains,
    stale or absent actor heartbeats, active model-probe holds, and invalid
    bus messages. A healthy factory yields ``attention_required: false`` and
    an empty exceptions object — tiny output. Verbosity is opt-in, never
    default: the live work board rows are included only with
    ``include_board`` (the board is always available as ``chains list``);
    per-chain drill-down lives in ``chains show``.

    The live board is genuinely live work only, concise by default: chains
    whose terminal fact (merge completed, cancellation applied, not-buildable
    verdict) exists on the bus are folded out, as is machinery
    self-observation noise (liveness heartbeats, provisioner custody chains).
    ``include_terminal`` exposes the folded history under ``terminal_chains``;
    ``full`` upgrades concise board rows to complete per-chain detail.
    """

    _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    now = datetime.now(timezone.utc)

    projection = monitoring.project_work_chains(facts, now=now)
    monitoring.derive_lane_positions(projection["live"])
    actor_rows = monitoring.project_actor_health(facts, now=now, stale_after_seconds=actor_stale_seconds)

    escalations = pending_interventions(database=database, catch_up=False)
    invalid_count = sum(
        1
        for event in facts
        if isinstance(event.get("_projection"), dict) and not event["_projection"].get("valid", True)
    )

    exceptions = monitoring.derive_exceptions(
        live_rows=projection["live"],
        actor_rows=actor_rows,
        open_interventions=escalations["interventions"],
        invalid_message_count=invalid_count,
        now=now,
        stall_threshold_seconds=stall_threshold_seconds,
        stale_after_seconds=actor_stale_seconds,
    )

    def concise(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "correlation_id": row["correlation_id"],
            "state": "in-flight",
            "title": row.get("title"),
            "phase": row.get("phase"),
            "phase_entered_at": row.get("phase_entered_at"),
            "time_in_phase_seconds": row.get("time_in_phase_seconds"),
            "lane": row.get("lane"),
            "event_count": row["event_count"],
            "first_time": row["first_time"],
            "last_time": row.get("last_time"),
        }

    def slim(entry: dict[str, Any]) -> dict[str, Any]:
        """Compact row for the default board: the baseline's small-enough-for-
        an-agent-context shape. ``full`` upgrades rows to complete detail."""

        keys = ("correlation_id", "state", "title", "phase", "last_time")
        return {key: entry[key] for key in keys if key in entry}

    def board_row(row: dict[str, Any]) -> dict[str, Any]:
        entry = concise(row)
        return entry if full else slim(entry)

    def terminal_state(kind: str | None) -> str:
        return {"merged": "completed", "cancelled": "cancelled", "rejected-at-gate": "rejected"}.get(
            kind or "", "in-flight"
        )

    board_rows = [concise(row) for row in projection["live"]]
    chains = {row["correlation_id"]: board_row(row) for row in projection["live"]}
    recent_merges = [
        {
            "correlation_id": row["correlation_id"],
            "title": row.get("title"),
            "last_time": row.get("last_time"),
        }
        for row in sorted(
            (row for row in projection["terminal"] if row.get("terminal") == "merged"),
            key=lambda row: str(row.get("last_time") or ""),
            reverse=True,
        )[:5]
    ]

    result: dict[str, Any] = {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "attention_required": exceptions["attention_required"],
        "exception_count": exceptions["exception_count"],
        "exceptions": exceptions["exceptions"],
        "live_work": {
            "in_flight_chain_count": len(projection["live"]),
            "chains": board_rows if include_board else [],
        },
        "actor_health": {
            "actor_count": len(actor_rows),
            "fresh_count": sum(1 for row in actor_rows if row["fresh"]),
        },
        "in_flight_chain_count": len(projection["live"]),
        "chains": chains,
        "pending_intervention_count": escalations["count"],
    }
    if recent_merges:
        # Same conditional-presence rule as interventions: noise when empty.
        result["recent_merges"] = recent_merges
    if escalations["interventions"]:
        # Open escalations are attention exceptions already; the flat list is
        # operator convenience detail — present only when non-empty, keeping a
        # healthy factory's output tiny per the exception-first contract.
        result["pending_interventions"] = escalations["interventions"]
    if include_terminal:
        terminal_entries: dict[str, Any] = {}
        for row in projection["terminal"]:
            entry = board_row(row)
            entry["state"] = terminal_state(row.get("terminal"))
            entry["terminal"] = row.get("terminal")
            terminal_entries[row["correlation_id"]] = entry
        for key, events in monitoring.group_by_correlation(facts).items():
            if key in chains or key in terminal_entries:
                continue
            if not monitoring.is_work_chain(events):
                # Noise groups (heartbeat-only telemetry, provisioner custody)
                # remain inspectable history when the operator asks for
                # everything, labelled honestly as in-flight machinery noise.
                times = sorted(str(e.get("time") or "") for e in events)
                entry = {
                    "correlation_id": key,
                    "state": "in-flight",
                    "title": monitoring._chain_title(events),
                    "phase": "unknown",
                    "last_time": times[-1] if times else None,
                }
                if full:
                    entry["event_count"] = len(events)
                    entry["first_time"] = times[0] if times else None
                terminal_entries[key] = entry
        result["terminal_chain_count"] = len(terminal_entries)
        result["terminal_chains"] = terminal_entries
    return result


def chains_list(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    state: str | None = None,
) -> dict[str, Any]:
    """List work chains known to the projection, most recent first.

    Work chains only: liveness heartbeats and other actor telemetry are never
    chains — they are projected as actor health instead (``actors health``).
    Terminal chains (merged, cancelled, rejected at the gate) appear only
    under the explicit ``--state completed`` filter, never in the default
    live listing.
    """

    _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    projection = monitoring.project_work_chains(facts)
    monitoring.derive_lane_positions(projection["live"])
    groups = monitoring.group_by_correlation(facts)

    def row_state(row: dict[str, Any]) -> str:
        terminal = row["terminal"]
        if terminal is not None:
            return {
                "merged": "completed",
                "cancelled": "cancelled",
                "rejected-at-gate": "rejected",
            }.get(terminal, "completed")
        return "in-flight"

    rows = []
    source = projection["live"] if state in (None, "in-flight") else projection["chains"]
    escalated_ids = {
        item.get("correlationid")
        for item in pending_interventions(database=database, catch_up=False)["interventions"]
    }
    for row in source:
        chain_state = row_state(row)
        if chain_state == "in-flight" and row["correlation_id"] in escalated_ids:
            chain_state = "escalated"
        if state is not None and chain_state != state:
            continue
        events = groups.get(row["correlation_id"], [])
        types = sorted({str(e.get("type") or "") for e in events})
        rows.append(
            {
                "correlation_id": row["correlation_id"],
                "state": chain_state,
                "terminal": row["terminal"],
                "phase": row.get("phase"),
                "title": row.get("title"),
                "event_count": row["event_count"],
                "first_time": row["first_time"],
                "last_time": row["last_time"],
                "lane": row.get("lane"),
                "event_types": types,
            }
        )
    rows.sort(key=lambda row: str(row.get("last_time") or ""), reverse=True)
    return {"chain_count": len(rows), "chains": rows}


def actors_health(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    stale_after_seconds: float = monitoring.DEFAULT_ACTOR_STALE_SECONDS,
) -> dict[str, Any]:
    """Actor health projected from liveness heartbeat telemetry.

    Heartbeats are actor telemetry, never work chains: this is their only
    projection surface. Freshness is a bounded-window derivation; stale
    actors are also exceptions in ``factory status``.
    """

    _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    rows = monitoring.project_actor_health(facts, stale_after_seconds=stale_after_seconds)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "actor_count": len(rows),
        "stale_after_seconds": stale_after_seconds,
        "actors": rows,
    }


def chain_show(
    correlation_id: str,
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Compact causal timeline of one chain reconstructed from bus facts.

    Every fact in the correlation group appears exactly once, in causal order,
    reduced to the envelope fields that carry causal meaning. Payloads are
    trimmed to compact summary keys so the drill-down fits an agent context.
    """

    _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    groups = monitoring.group_by_correlation(facts)
    events = groups.get(str(correlation_id))
    if events is None:
        raise OpsUsageError(
            f"no chain with correlation id {correlation_id!r} exists in the bus-derived projection; "
            "list known chains with: factory chains list"
        )

    timeline = []
    for index, event in enumerate(events, start=1):
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        summary: dict[str, Any] = {}
        for key in (
            "title", "outcome", "verdict", "summary", "component", "status",
            "repository", "pr_number", "resolution", "work_id",
        ):
            if key in data:
                value = data[key]
                summary[key] = (value[:200] + "…") if isinstance(value, str) and len(value) > 200 else value
        timeline.append(
            {
                "seq": index,
                "id": event.get("id"),
                "type": event.get("type"),
                "time": event.get("time"),
                "actor": event.get("actor"),
                "causationid": event.get("causationid"),
                "valid": (
                    event["_projection"].get("valid", True)
                    if isinstance(event.get("_projection"), dict)
                    else True
                ),
                "summary": summary,
            }
        )

    is_work = monitoring.is_work_chain(events)
    terminal = monitoring.derive_terminal(events)
    result: dict[str, Any] = {
        "correlation_id": str(correlation_id),
        "is_work_chain": is_work,
        "terminal": terminal,
        "event_count": len(events),
        "timeline": timeline,
        "not_found": False,
    }
    if is_work and terminal is None:
        result["phase"] = monitoring.derive_phase(events)
    if not is_work:
        result["telemetry_note"] = (
            "this correlation group carries no work-anchor facts; it is actor telemetry, "
            "not a work chain — inspect actor health with: factory actors health"
        )
    return {"chain": result, "not_found": False}


def pending_interventions(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    catch_up: bool = True,
) -> dict[str, Any]:
    """Intervention requests that have no resolving fact yet."""

    if catch_up:
        _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    resolved_ids = {
        str(event.get("causationid"))
        for event in facts
        if str(event.get("type") or "").startswith("ai_factory.human_intervention.resolved.")
    }
    open_interventions = []
    for event in facts:
        if str(event.get("type") or "") != INTERVENTION_REQUESTED:
            continue
        if str(event.get("id")) in resolved_ids:
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        open_interventions.append(
            {
                "intervention_id": event.get("id"),
                "correlationid": event.get("correlationid"),
                "time": event.get("time"),
                "summary": data.get("summary"),
                "options": data.get("options") or [],
            }
        )
    open_interventions.sort(key=lambda row: str(row.get("time") or ""))
    return {"count": len(open_interventions), "interventions": open_interventions}


def show_intervention(
    intervention_id: str,
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Describe one open intervention: what it asks, which options are valid, how to resolve it.

    This is the live enum-discovery surface for the ``resolve`` write verb.
    """

    _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    request = None
    for event in facts:
        if str(event.get("type") or "") == INTERVENTION_REQUESTED and str(event.get("id")) == intervention_id:
            request = event
            break
    if request is None:
        raise OpsUsageError(
            f"no intervention request with id {intervention_id!r} found in the bus-derived projection; "
            "list pending interventions with: factory status"
        )
    already_resolved = any(
        str(event.get("type") or "").startswith("ai_factory.human_intervention.resolved.")
        and str(event.get("causationid")) == intervention_id
        for event in facts
    )
    data = request.get("data") if isinstance(request.get("data"), dict) else {}
    options = data.get("options") or []
    return {
        "intervention_id": intervention_id,
        "correlationid": request.get("correlationid"),
        "time": request.get("time"),
        "summary": data.get("summary"),
        "context": data.get("context"),
        "options": options,
        "already_resolved": already_resolved,
        "resolution_contract": {
            "resolution": "required free-text resolution statement (min length 1)",
            "chosen_option": (
                "optional; when the request declared options, pass exactly one of them verbatim"
                if options
                else "optional; the request declared no options, so any short label is acceptable"
            ),
        },
        "how_to_resolve": (
            f"factory resolve {intervention_id} --resolution '<text>'"
            + (" --option '<one of the listed options, verbatim>'" if options else "")
            + " --dry-run   # validate first, then republish without --dry-run"
        ),
    }


def events_tail(
    *,
    count: int = 10,
    topic: str = "ai-factory.events.v1",
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Finite read-only inspection of the last bus facts (full replay, last N kept)."""

    try:
        messages = list(
            replay_events(topic, timeout_seconds=timeout_seconds)
        )
    except ConfigurationError as error:
        raise OpsConfigurationError(str(error)) from error
    except EventSdkError as error:
        raise OpsBrokerError(str(error)) from error
    events = []
    for message in messages[-count:]:
        document = message.document if isinstance(message.document, dict) else {}
        events.append(
            {
                "offset": message.offset,
                "partition": message.partition,
                "id": document.get("id"),
                "type": document.get("type"),
                "time": document.get("time"),
                "actor": document.get("actor"),
                "correlationid": document.get("correlationid"),
                "subject": document.get("subject"),
                "valid": message.is_valid,
                "decode_error": message.decode_error,
                "data": document.get("data"),
            }
        )
    return {
        "topic": topic,
        "returned": len(events),
        "total_replayed": len(messages),
        "events": events,
    }


def events_query(
    *,
    topic: str = "ai-factory.events.v1",
    type_filter: str | None = None,
    correlation_id: str | None = None,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Full read-only replay of one approved topic with optional filters."""

    try:
        messages = list(replay_events(topic, timeout_seconds=timeout_seconds))
    except ConfigurationError as error:
        raise OpsConfigurationError(str(error)) from error
    except EventSdkError as error:
        raise OpsBrokerError(str(error)) from error
    events = []
    for message in messages:
        document = message.document if isinstance(message.document, dict) else {}
        if type_filter is not None and str(document.get("type") or "") != type_filter:
            continue
        if correlation_id is not None and str(document.get("correlationid") or "") != correlation_id:
            continue
        events.append(
            {
                "offset": message.offset,
                "id": document.get("id"),
                "type": document.get("type"),
                "time": document.get("time"),
                "actor": document.get("actor"),
                "correlationid": document.get("correlationid"),
                "causationid": document.get("causationid"),
                "valid": message.is_valid,
                "decode_error": message.decode_error,
                "data": document.get("data"),
            }
        )
    return {
        "topic": topic,
        "filters": {"type": type_filter, "correlation_id": correlation_id},
        "returned": len(events),
        "total_replayed": len(messages),
        "events": events,
    }


# ---------------------------------------------------------------------------
# Write verbs
# ---------------------------------------------------------------------------


def cancel_work(
    work_id: str,
    *,
    reason: str,
    actor: str | None = None,
    dry_run: bool = False,
    topic: str = DEFAULT_PUBLISH_TOPIC,
) -> dict[str, Any]:
    """Publish the operator-only work_cancellation.requested fact (validate-first)."""

    if not reason or not str(reason).strip():
        raise OpsUsageError("--reason must be a non-empty human-readable cancellation reason")
    try:
        uuid.UUID(str(work_id))
    except (ValueError, AttributeError, TypeError) as error:
        raise OpsUsageError(
            f"work id {work_id!r} is not a UUID; cancellation is keyed by the intake submission "
            "event id, the chain correlation root id, or the reactor registration event id — "
            "find it with: factory chains list"
        ) from error
    event = construct_event(
        type=CANCELLATION_REQUESTED,
        source=OPERATOR_SOURCE,
        actor=_actor_urn(actor),
        data={"work_id": str(work_id), "reason": str(reason)},
    )
    return _publish_event(event, dry_run=dry_run, topic=topic)


def resolve_intervention(
    intervention_id: str,
    *,
    resolution: str,
    option: str | None = None,
    guidance: str | None = None,
    actor: str | None = None,
    dry_run: bool = False,
    topic: str = DEFAULT_PUBLISH_TOPIC,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    lookup_intervention: bool = True,
) -> dict[str, Any]:
    """Publish human_intervention.resolved caused by the open intervention request.

    The resolution event is only truthful when caused by the actual request,
    so the request must exist in the bus-derived projection. When the request
    declared options and the operator chose one, the choice must match verbatim.
    """

    if not resolution or not str(resolution).strip():
        raise OpsUsageError("--resolution must be a non-empty resolution statement")
    try:
        uuid.UUID(str(intervention_id))
    except (ValueError, AttributeError, TypeError) as error:
        raise OpsUsageError(
            f"intervention id {intervention_id!r} is not a UUID; inspect open interventions "
            "with: factory status   or:   factory resolve --show <intervention-id>"
        ) from error

    request_event: dict[str, Any] | None = None
    if lookup_intervention:
        _catch_up_projection(database, timeout_seconds)
        facts = list(load_facts(database))
        for event in facts:
            if str(event.get("type") or "") == INTERVENTION_REQUESTED and str(event.get("id")) == intervention_id:
                request_event = event
                break
        if request_event is None:
            raise OpsUsageError(
                f"no intervention request with id {intervention_id!r} found in the bus-derived projection; "
                "a resolution must be caused by an existing request — inspect it first with: "
                f"factory resolve --show {intervention_id}"
            )
        options = (request_event.get("data") or {}).get("options") or []
        if option is not None and options and option not in options:
            raise OpsUsageError(
                f"chosen option {option!r} is not one of the declared options for intervention "
                f"{intervention_id}: {options!r}; pass one verbatim or omit --option"
            )

    payload: dict[str, Any] = {"resolution": str(resolution)}
    if option is not None:
        payload["chosen_option"] = str(option)
    extensions: dict[str, Any] = {}
    event_kwargs: dict[str, Any] = {}
    if request_event is not None:
        event_kwargs["caused_by"] = {
            "id": request_event["id"],
            "correlationid": request_event["correlationid"],
        }
    else:
        # Validation-only path without bus access (tests, offline validation):
        # the correlation cannot be derived, so the event stands as a root in
        # dry-run output and is never publishable truthfully.
        event_kwargs["caused_by"] = None

    event = construct_event(
        type=INTERVENTION_RESOLVED,
        source=OPERATOR_SOURCE,
        actor=_actor_urn(actor),
        data=payload,
        **event_kwargs,
    )
    if guidance is not None and str(guidance).strip():
        # Operator guidance belongs to the resolution statement's semantics; the
        # contract payload is closed, so guidance travels as a CloudEvents
        # extension attribute rather than as an invented payload member.
        event["operatorguidance"] = str(guidance)
    result = _publish_event(event, dry_run=dry_run, topic=topic)
    result["intervention_id"] = str(intervention_id)
    return result


def declare_merge(
    *,
    pr_number: int,
    commit: str,
    repository: str,
    summary: str | None = None,
    merge_commit: str | None = None,
    branch: str | None = None,
    actor: str | None = None,
    dry_run: bool = False,
    topic: str = DEFAULT_PUBLISH_TOPIC,
) -> dict[str, Any]:
    """Publish a merge.completed v2 fact for a merge performed outside the machinery."""

    if not isinstance(pr_number, int) or pr_number < 1:
        raise OpsUsageError(f"--pr must be a positive integer pull-request number, got {pr_number!r}")
    if not commit or not str(commit).strip():
        raise OpsUsageError("--commit must be the non-empty validated head commit SHA that was merged")
    if not repository or not str(repository).strip():
        raise OpsUsageError("--repository must be a non-empty repository slug such as galiprandi/ai-factory")
    payload: dict[str, Any] = {
        "repository": str(repository),
        "summary": str(summary) if summary else f"operator-declared merge of PR #{pr_number}",
        "commit": str(commit),
        "pr_number": pr_number,
        "pr_url": f"https://github.com/{repository}/pull/{pr_number}",
    }
    if merge_commit:
        payload["merge_commit"] = str(merge_commit)
    if branch:
        payload["branch"] = str(branch)
    event = construct_event(
        type=MERGE_COMPLETED_V2,
        source=OPERATOR_SOURCE,
        actor=_actor_urn(actor),
        data=payload,
    )
    return _publish_event(event, dry_run=dry_run, topic=topic)


def submit_pitch(
    pitch_file: str,
    *,
    title: str | None = None,
    actor: str | None = None,
    dry_run: bool = False,
    topic: str = DEFAULT_PUBLISH_TOPIC,
) -> dict[str, Any]:
    """Ingest one approved pitch file as a pitch.approved fact (validate-first).

    The complete UTF-8 file text becomes the payload ``pitch_text``, exactly
    like the ingestion API path this verb wraps.
    """

    path = Path(pitch_file)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise OpsUsageError(f"cannot read pitch file {pitch_file!r}: {error}") from error
    try:
        pitch_text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise OpsUsageError(f"pitch file {pitch_file!r} is not valid UTF-8: {error}") from error
    if not pitch_text.strip():
        raise OpsUsageError(f"pitch file {pitch_file!r} is empty; an approved pitch must carry text")
    resolved_title = str(title).strip() if title and str(title).strip() else path.stem
    event = construct_event(
        type=PITCH_APPROVED,
        source=OPERATOR_SOURCE,
        actor=_actor_urn(actor),
        data={"title": resolved_title, "pitch_text": pitch_text},
    )
    return _publish_event(event, dry_run=dry_run, topic=topic)
