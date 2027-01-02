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
from pathlib import Path
from typing import Any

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
    get_chain,
    in_flight,
    load_facts,
    update_projection,
)
from ai_factory_events.publishing import DEFAULT_PUBLISH_TOPIC

INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED = "ai_factory.human_intervention.resolved.v1"
CANCELLATION_REQUESTED = "ai_factory.work_cancellation.requested.v1"
CANCELLATION_APPLIED_PREFIX = "ai_factory.work_cancellation.applied."
MERGE_COMPLETED_V2 = "ai_factory.merge.completed.v2"
PITCH_APPROVED = "ai_factory.pitch.approved.v1"
INTAKE_SUBMITTED = "ai_factory.intake.submitted.v1"
INTAKE_VERDICT_RECORDED = "ai_factory.intake.verdict_recorded.v1"
LIVENESS_HEARTBEAT = "ai_factory.liveness.heartbeat.v1"
REACTOR_FACT_PREFIX = "ai_factory.reactor."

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


def _catch_up_projection(database: str, timeout_seconds: float):
    try:
        return update_projection(
            database,
            replay_kwargs={"timeout_seconds": timeout_seconds},
        )
    except ConfigurationError as error:
        raise OpsConfigurationError(str(error)) from error
    except EventSdkError as error:
        raise OpsBrokerError(str(error)) from error


# ---------------------------------------------------------------------------
# Question-driven read surface — dashboard-shaped structured documents
# ---------------------------------------------------------------------------
#
# Every read verb below returns a document with the stable section keys a
# dashboard consumes: ``exceptions`` / ``in_flight`` / ``recent_completed`` /
# ``actor_health`` (plus ``projection`` provenance). The CLI rendering is a
# thin adapter over these documents; no presentation logic lives here.

BOARD_SCHEMA_VERSION = 1


def _parse_time(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        from datetime import datetime, timezone

        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_terminal_type(event_type: str) -> bool:
    return (
        ".completed." in event_type
        or event_type.endswith(".completed")
        or event_type.startswith(CANCELLATION_APPLIED_PREFIX)
    )


def _chain_terminal_outcome(events: list[dict[str, Any]]) -> str | None:
    """Terminal outcome of one chain from bus evidence, or None when still open.

    Terminal signals: a merge completion, a work_cancellation.applied fact, or
    a gatekeeper ``not-buildable`` verdict (the chain's explicit terminal
    rejection). ``uncertain`` verdicts and implementation/audit completions are
    NOT chain-terminal: the chain may legitimately continue (re-dispatch, audit
    retry, merge still pending).
    """

    for event in events:
        typ = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if typ.startswith("ai_factory.merge.completed.") or typ == "ai_factory.merger.merge_completed.v1":
            return "merged"
        if typ.startswith(CANCELLATION_APPLIED_PREFIX):
            return "cancelled"
        if typ == INTAKE_VERDICT_RECORDED and data.get("verdict") == "not-buildable":
            return "not-buildable"
    return None


def _chain_title(events: list[dict[str, Any]]) -> str | None:
    """Best-evidence title for a chain: intake/pitch/reactor registration text."""

    for event in events:
        typ = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if typ == INTAKE_SUBMITTED and isinstance(data.get("title"), str):
            return data["title"]
        if typ == PITCH_APPROVED and isinstance(data.get("title"), str):
            return data["title"]
    for event in events:
        typ = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if typ.endswith("reactor.work_registered.v1") and isinstance(data.get("title"), str):
            return data["title"]
    return None


def _chain_pr(events: list[dict[str, Any]]) -> int | None:
    for event in events:
        typ = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if typ.startswith("ai_factory.merge.completed.") or typ == "ai_factory.merger.merge_completed.v1":
            pr = data.get("pr_number")
            if isinstance(pr, int):
                return pr
    return None


def _chain_phase(events: list[dict[str, Any]]) -> str:
    """Most advanced bus-evidenced phase of the chain, latest evidence first."""

    types = {str(e.get("type") or "") for e in events}
    if any(t.startswith("ai_factory.merge.completed.") or t == "ai_factory.merger.merge_completed.v1" for t in types):
        return "merged"
    if any(t.startswith("ai_factory.audit.completed.") for t in types):
        return "audited"
    if any(t.startswith("ai_factory.implementation.completed.") for t in types):
        return "implemented"
    if INTAKE_VERDICT_RECORDED in types:
        return "verdict-recorded"
    if any(t.startswith(REACTOR_FACT_PREFIX) for t in types):
        return "reactor-registered"
    if INTAKE_SUBMITTED in types or PITCH_APPROVED in types:
        return "submitted"
    return "evidence-only"


def _group_by_correlation(facts: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for event in facts:
        key = str(event.get("correlationid") or event.get("id") or "unknown")
        groups.setdefault(key, []).append(event)
    for group in groups.values():
        group.sort(key=lambda e: (str(e.get("time") or ""), str(e.get("id") or "")))
    return groups


def _work_row(correlation_id: str, events: list[dict[str, Any]], *, now_unix: float) -> dict[str, Any]:
    first_time = next((str(e.get("time")) for e in events if e.get("time")), None)
    last_time = next((str(e.get("time")) for e in reversed(events) if e.get("time")), None)
    first_unix = _parse_time(first_time)
    last_unix = _parse_time(last_time)
    terminal = _chain_terminal_outcome(events)
    escalation_open = _chain_has_open_intervention(events)
    return {
        "correlation_id": correlation_id,
        "title": _chain_title(events),
        "pr_number": _chain_pr(events),
        "phase": _chain_phase(events),
        "terminal_outcome": terminal,
        "escalated": escalation_open,
        "first_time": first_time,
        "last_time": last_time,
        "age_seconds": round(now_unix - first_unix, 1) if first_unix else None,
        "silence_seconds": round(now_unix - last_unix, 1) if last_unix else None,
        "event_count": len(events),
    }


def _chain_has_open_intervention(events: list[dict[str, Any]]) -> bool:
    resolved = {
        str(e.get("causationid"))
        for e in events
        if str(e.get("type") or "").startswith("ai_factory.human_intervention.resolved.")
    }
    return any(
        str(e.get("type") or "") == INTERVENTION_REQUESTED and str(e.get("id")) not in resolved
        for e in events
    )


def _exceptions_section(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open interventions with their chain context — what needs operator attention."""

    resolved_ids = {
        str(e.get("causationid"))
        for e in facts
        if str(e.get("type") or "").startswith("ai_factory.human_intervention.resolved.")
    }
    rows = []
    for event in facts:
        if str(event.get("type") or "") != INTERVENTION_REQUESTED:
            continue
        if str(event.get("id")) in resolved_ids:
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        rows.append(
            {
                "intervention_id": event.get("id"),
                "correlation_id": event.get("correlationid"),
                "time": event.get("time"),
                "summary": data.get("summary"),
                "options": data.get("options") or [],
            }
        )
    rows.sort(key=lambda row: str(row.get("time") or ""))
    return rows


def _actor_health_section(facts: list[dict[str, Any]], *, now_unix: float) -> dict[str, Any]:
    """Latest liveness heartbeat per component: evidence-only, no invented state."""

    heartbeats: dict[str, dict[str, Any]] = {}
    for event in facts:
        if str(event.get("type") or "") != LIVENESS_HEARTBEAT:
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        component = str(data.get("component") or event.get("actor") or "unknown")
        emitted = data.get("emitted_at_unix")
        existing = heartbeats.get(component)
        if existing is None or (isinstance(emitted, (int, float)) and emitted > existing["emitted_at_unix"]):
            heartbeats[component] = {
                "component": component,
                "emitted_at_unix": float(emitted) if isinstance(emitted, (int, float)) else 0.0,
                "time": event.get("time"),
                "active_job_id": data.get("active_job_id"),
                "active_job_started_at_unix": data.get("active_job_started_at_unix"),
                "jobs_completed": data.get("jobs_completed"),
            }
    components = []
    for component, row in sorted(heartbeats.items()):
        entry = dict(row)
        if row["emitted_at_unix"]:
            entry["silence_seconds"] = round(now_unix - row["emitted_at_unix"], 1)
        else:
            entry["silence_seconds"] = None
        components.append(entry)
    if not components:
        return {
            "components": [],
            "visibility_note": "no liveness heartbeat facts exist in the projection window; absence of heartbeats is not evidence of death",
        }
    return {"components": components, "visibility_note": None}


def _board_document(
    facts: list[dict[str, Any]],
    *,
    projection_meta: dict[str, Any],
) -> dict[str, Any]:
    """Compose the stable dashboard-shaped board document from projected facts."""

    now_unix = __import__("time").time()
    groups = _group_by_correlation(facts)
    # Liveness heartbeats are high-volume operational telemetry, not work
    # chains: they belong to the actor_health section, never to in-flight work.
    work_groups = {
        key: [e for e in events if str(e.get("type") or "") != LIVENESS_HEARTBEAT]
        for key, events in groups.items()
    }
    work_groups = {key: events for key, events in work_groups.items() if events}

    in_flight_rows = []
    completed_rows = []
    for key, events in work_groups.items():
        row = _work_row(key, events, now_unix=now_unix)
        if row["terminal_outcome"] is None:
            in_flight_rows.append(row)
        else:
            completed_rows.append(row)
    in_flight_rows.sort(key=lambda row: str(row.get("first_time") or ""))
    completed_rows.sort(key=lambda row: str(row.get("last_time") or ""), reverse=True)

    merges = [
        {
            "id": event.get("id"),
            "time": event.get("time"),
            "correlation_id": event.get("correlationid"),
            "summary": (event.get("data") or {}).get("summary"),
            "repository": (event.get("data") or {}).get("repository"),
            "pr_number": (event.get("data") or {}).get("pr_number"),
        }
        for event in facts
        if str(event.get("type") or "").startswith("ai_factory.merge.completed.")
        or str(event.get("type") or "") == "ai_factory.merger.merge_completed.v1"
    ]
    merges.sort(key=lambda row: str(row.get("time") or ""))

    return {
        "board_schema_version": BOARD_SCHEMA_VERSION,
        "generated_at": _now_iso(),
        "exceptions": _exceptions_section(facts),
        "in_flight": in_flight_rows,
        "recent_completed": completed_rows[:10],
        "recent_merges": list(reversed(merges[-5:])),
        "actor_health": _actor_health_section(facts, now_unix=now_unix),
        "projection": projection_meta,
        "visibility_note": (
            "Live means live according to bus facts. Actor-internal progress is not on the bus; "
            "absence of completion is the only honest in-flight signal."
        ),
    }


def _projection_meta(status_obj: Any) -> dict[str, Any]:
    return {
        "mode": getattr(status_obj, "mode", None),
        "fact_count": getattr(status_obj, "fact_count", None),
        "new_message_count": getattr(status_obj, "new_message_count", None),
        "rebuilt": getattr(status_obj, "rebuilt", None),
        "rebuild_reason": getattr(status_obj, "rebuild_reason", None),
        "checkpoints": [list(pair) for pair in getattr(status_obj, "checkpoints", ()) or ()],
    }


def factory_status(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Board answering "¿Estado?": exceptions, in-flight work, recent completions, actor health.

    Read path: persistent incremental projection catch-up (delta-only in steady
    state) then derivation over projected facts. The returned document carries
    the stable dashboard section keys: exceptions / in_flight / recent_completed
    / actor_health.
    """

    status_obj = _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    document = _board_document(facts, projection_meta=_projection_meta(status_obj))
    # Backwards-compatible aggregate keys retained from the pre-board surface.
    document["in_flight_chain_count"] = len(document["in_flight"])
    document["pending_intervention_count"] = len(document["exceptions"])
    document["pending_interventions"] = document["exceptions"]
    return document


def production_status(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    recent_limit: int = 10,
) -> dict[str, Any]:
    """Answer "¿Qué está produciendo la fábrica?": in-flight chains plus recently
    completed work in one glanceable unit, same stable section keys as the board."""

    status_obj = _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    document = _board_document(facts, projection_meta=_projection_meta(status_obj))
    document["recent_completed"] = document["recent_completed"][:recent_limit]
    document["question"] = "que-esta-produciendo-la-fabrica"
    document["summary"] = {
        "in_flight_count": len(document["in_flight"]),
        "recent_completed_count": len(document["recent_completed"]),
        "merged_count": sum(1 for row in document["recent_completed"] if row["terminal_outcome"] == "merged"),
    }
    return document


def resolve_work_handle(
    handle: str,
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Answer "¿El trabajo X ya está?" — point status of one piece of work.

    The handle may be a correlation id prefix, a pull-request number, or a
    case-insensitive title fragment. Zero matches is an instructional
    not-found error; multiple matches is an instructional ambiguity error
    listing candidates — never a guess.
    """

    if not handle or not str(handle).strip():
        raise OpsUsageError("the work handle must be non-empty: correlation id prefix, PR number, or title fragment")
    handle = str(handle).strip()

    status_obj = _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    groups = _group_by_correlation(facts)
    work_groups = {
        key: [e for e in events if str(e.get("type") or "") != LIVENESS_HEARTBEAT]
        for key, events in groups.items()
    }
    work_groups = {key: events for key, events in work_groups.items() if events}

    now_unix = __import__("time").time()
    rows = {key: _work_row(key, events, now_unix=now_unix) for key, events in work_groups.items()}

    matches: list[str] = []
    matched_via = None
    # 1. PR number: exact, unambiguous by nature.
    if handle.isdigit():
        pr_number = int(handle)
        matches = [key for key, row in rows.items() if row.get("pr_number") == pr_number]
        matched_via = "pr_number"
    # 2. Correlation id prefix.
    if not matches:
        lowered = handle.lower()
        prefix_matches = [key for key in rows if key.lower().startswith(lowered)]
        if prefix_matches:
            matches = prefix_matches
            matched_via = "correlation_prefix"
    # 3. Title fragment, case-insensitive substring.
    if not matches:
        lowered = handle.lower()
        title_matches = [
            key for key, row in rows.items()
            if isinstance(row.get("title"), str) and lowered in row["title"].lower()
        ]
        if title_matches:
            matches = title_matches
            matched_via = "title_fragment"

    if not matches:
        raise OpsUsageError(
            f"no work matches handle {handle!r} as correlation id prefix, PR number, or title "
            "fragment in the bus-derived projection; list current production with: factory production"
        )
    if len(matches) > 1:
        candidates = [
            {
                "correlation_id": key,
                "title": rows[key].get("title"),
                "pr_number": rows[key].get("pr_number"),
                "phase": rows[key].get("phase"),
                "terminal_outcome": rows[key].get("terminal_outcome"),
                "last_time": rows[key].get("last_time"),
            }
            for key in sorted(matches, key=lambda k: str(rows[k].get("last_time") or ""), reverse=True)[:10]
        ]
        error = OpsUsageError(
            f"handle {handle!r} is ambiguous: it matches {len(matches)} work chains; "
            "re-run with a longer correlation id prefix or an exact PR number"
        )
        error.candidates = candidates  # type: ignore[attr-defined]
        raise error

    key = matches[0]
    row = rows[key]
    chain_events = work_groups[key]
    answer = (
        "yes, terminal" if row["terminal_outcome"] is not None else "not yet, still in flight"
    )
    return {
        "question": "el-trabajo-x-ya-esta",
        "handle": handle,
        "matched_via": matched_via,
        "answer": answer,
        "is_terminal": row["terminal_outcome"] is not None,
        "work": row,
        "exceptions": _exceptions_section(chain_events),
        "timeline": [
            {
                "id": e.get("id"),
                "type": e.get("type"),
                "time": e.get("time"),
                "actor": e.get("actor"),
                "summary": (e.get("data") or {}).get("summary") if isinstance(e.get("data"), dict) else None,
            }
            for e in chain_events
        ],
        "projection": _projection_meta(status_obj),
    }


def stall_report(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    silence_threshold_seconds: float = 3600.0,
) -> dict[str, Any]:
    """Answer "¿Está trabada?": in-flight chains silent beyond a threshold.

    Lane position is considered: a chain whose most recent evidence is an
    in-progress dispatcher job (heartbeat evidence) is distinguished from one
    with no evidence of any actor attention. Terminal verdicts (merged,
    cancelled, not-buildable) are excluded by construction — only chains with
    no terminal outcome are examined.
    """

    status_obj = _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    document = _board_document(facts, projection_meta=_projection_meta(status_obj))
    now_unix = __import__("time").time()

    health = document["actor_health"]
    dispatcher = next(
        (c for c in health.get("components", []) if "dispatcher" in str(c.get("component"))),
        None,
    )
    dispatcher_active_job = dispatcher.get("active_job_id") if dispatcher else None

    stalled = []
    not_stalled = []
    for row in document["in_flight"]:
        silence = row.get("silence_seconds")
        if silence is None or silence <= silence_threshold_seconds:
            not_stalled.append(row)
            continue
        lane = "unknown"
        if row.get("escalated"):
            lane = "escalated-awaiting-operator"
        elif dispatcher_active_job:
            lane = "dispatcher-lane-occupied-by-other-job"
        elif dispatcher is not None:
            lane = "dispatcher-lane-free-no-evidence-of-attention"
        entry = dict(row)
        entry["lane_evidence"] = lane
        entry["silence_threshold_seconds"] = silence_threshold_seconds
        stalled.append(entry)

    stalled.sort(key=lambda row: -(row.get("silence_seconds") or 0))
    return {
        "question": "esta-trabada",
        "answer": "yes" if stalled else "no",
        "stalled_count": len(stalled),
        "stalled": stalled,
        "in_flight_not_stalled_count": len(not_stalled),
        "exceptions": document["exceptions"],
        "actor_health": health,
        "silence_threshold_seconds": silence_threshold_seconds,
        "generated_at": document["generated_at"],
        "projection": document["projection"],
        "visibility_note": (
            "Stall means: no terminal outcome and no new bus fact for longer than the threshold. "
            "A running actor emits no intermediate facts, so silence near the threshold is weak "
            "evidence; lane evidence disambiguates what the projection can honestly see."
        ),
    }


# ---------------------------------------------------------------------------
# Legacy-shaped read verbs (kept intact; the board verbs above build on them)
# ---------------------------------------------------------------------------


def chains_list(
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
    state: str | None = None,
) -> dict[str, Any]:
    """List correlation chains known to the projection, most recent first."""

    _catch_up_projection(database, timeout_seconds)
    facts = list(load_facts(database))
    groups: dict[str, list[dict[str, Any]]] = {}
    for event in facts:
        key = str(event.get("correlationid") or event.get("id") or "unknown")
        groups.setdefault(key, []).append(event)

    rows = []
    for key, events in groups.items():
        types = [str(e.get("type") or "") for e in events]
        terminal = any(".completed." in t for t in types)
        escalated = any("intervention" in t for t in types) and not any(
            t.startswith("ai_factory.human_intervention.resolved.") for t in types
        )
        chain_state = "completed" if terminal else ("escalated" if escalated else "in-flight")
        times = sorted(str(e.get("time") or "") for e in events)
        rows.append(
            {
                "correlation_id": key,
                "state": chain_state,
                "event_count": len(events),
                "first_time": times[0] if times else None,
                "last_time": times[-1] if times else None,
                "event_types": sorted(set(types)),
            }
        )
    rows.sort(key=lambda row: str(row.get("last_time") or ""), reverse=True)
    if state is not None:
        rows = [row for row in rows if row["state"] == state]
    return {"chain_count": len(rows), "chains": rows}


def chain_show(
    correlation_id: str,
    *,
    database: str = DEFAULT_DATABASE,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Per-chain timeline and state from bus facts."""

    _catch_up_projection(database, timeout_seconds)
    chain = get_chain(database, correlation_id)
    if chain is None:
        raise OpsUsageError(
            f"no chain with correlation id {correlation_id!r} exists in the bus-derived projection; "
            "list known chains with: factory chains list"
        )
    return {"chain": chain, "not_found": False}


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
