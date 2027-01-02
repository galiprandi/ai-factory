"""Monitoring projection for the ``factory`` CLI: work-vs-telemetry discrimination,
chain lifecycle phases, actor health, and exception detection.

Every derivation here is a pure projection-layer fold over existing bus facts.
No event semantics are invented: a chain is a *work chain* only when it carries
work-intent evidence (an intake submission, a pitch approval, or a lifecycle
completion fact), because work in this factory begins with one of those.
Liveness heartbeats are actor telemetry and never constitute work chains —
this discrimination is mechanical: telemetry-only correlation groups are
excluded from every chain surface and projected instead as actor health.

Lifecycle phases are derived only from facts the chain itself carries:

- ``intake``     — submission exists, no gatekeeper verdict yet
- ``gatekeeper`` — verdict recorded as buildable, no pitch approval yet
- ``build``      — pitch approved, no terminal implementation fact for the
                   latest build cycle (the stage earlier projections labelled
                   with the raw fact name "pitch-approved")
- ``audit``      — implementation completed with outcome ``completed``, no
                   audit verdict tied to that implementation yet (the stage
                   earlier projections labelled "implementation")
- ``merge``      — audit passed, no merge completion fact yet
- ``correction`` — latest audit rejected, or implementation outcome was
                   ``blocked``: the chain is cycling back through correction
- ``unknown``    — the facts do not determine any of the above honestly

Terminal chains (merge completed, cancellation applied, or a final
not-buildable intake verdict with no later progress) never appear in the
live board.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

# Event type families (version suffixes are matched by prefix so that additive
# v2 evolutions project identically without projection-layer edits).
LIVENESS_HEARTBEAT_PREFIX = "ai_factory.liveness.heartbeat."
INTAKE_SUBMITTED_PREFIX = "ai_factory.intake.submitted."
INTAKE_VERDICT_PREFIX = "ai_factory.intake.verdict_recorded."
PITCH_APPROVED_PREFIX = "ai_factory.pitch.approved."
IMPLEMENTATION_COMPLETED_PREFIX = "ai_factory.implementation.completed."
AUDIT_COMPLETED_PREFIX = "ai_factory.audit.completed."
MERGE_COMPLETED_PREFIX = "ai_factory.merge.completed."
INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED_PREFIX = "ai_factory.human_intervention.resolved."
CANCELLATION_APPLIED_PREFIX = "ai_factory.work_cancellation.applied."

# Telemetry types never constitute a work chain, even in aggregates.
TELEMETRY_TYPE_PREFIXES = (
    LIVENESS_HEARTBEAT_PREFIX,
)

# A correlation group is a work chain only when it carries at least one of
# these work-intent fact families. Everything else (reactor bookkeeping,
# provisioner instance telemetry, heartbeats) is actor/infrastructure noise
# unless it causally attaches to a work-bearing chain.
WORK_ANCHOR_PREFIXES = (
    INTAKE_SUBMITTED_PREFIX,
    PITCH_APPROVED_PREFIX,
    IMPLEMENTATION_COMPLETED_PREFIX,
)

# Stall detection: an in-flight chain whose newest fact is older than this
# many seconds is reported as a stalled-chain exception. The value is
# conservative: a single build job legitimately runs for tens of minutes
# without emitting intermediate bus facts (the honesty bound of the current
# contract), so the threshold sits well beyond the slowest observed cycle.
#
# Lane position is considered before naming a stall (pitch use case 1): a
# chain queued behind other chains in its lane (position > 1) is silent BY
# DESIGN — the lane leader owns the executor — so queue silence is never a
# stall exception. Only lane-active chains (position 1) and chains with no
# derivable lane are stall-judged.
DEFAULT_STALL_THRESHOLD_SECONDS = 4 * 60 * 60  # 4 hours

# Actor freshness: heartbeats are emitted every ~30 seconds in both idle and
# busy states; the liveness supervisor's silence window is the operational
# reference. An actor whose newest heartbeat is older than this is stale.
DEFAULT_ACTOR_STALE_SECONDS = 10 * 60  # 10 minutes

PHASES = ("intake", "gatekeeper", "build", "audit", "merge", "correction", "unknown")


def _type(event: dict[str, Any]) -> str:
    return str(event.get("type") or "")


def _matches(event_type: str, prefix: str) -> bool:
    return event_type.startswith(prefix)


def _is_telemetry(event: dict[str, Any]) -> bool:
    typ = _type(event)
    return any(typ.startswith(prefix) for prefix in TELEMETRY_TYPE_PREFIXES)


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _seconds_between(earlier: datetime | None, later: datetime) -> float | None:
    if earlier is None:
        return None
    return max(0.0, (later - earlier).total_seconds())


def group_by_correlation(events: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group facts by correlation id, ordered by (time, id) inside each group."""

    groups: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        key = event.get("correlationid") or event.get("id")
        if key is None:
            continue
        groups.setdefault(str(key), []).append(event)
    for group in groups.values():
        group.sort(key=lambda e: (str(e.get("time") or ""), str(e.get("id") or "")))
    return groups


def is_work_chain(events: list[dict[str, Any]]) -> bool:
    """Mechanical work-vs-telemetry discrimination.

    A chain is work only when it carries at least one work-anchor fact.
    Heartbeat-only and other telemetry-only groups are never work chains.
    """

    for event in events:
        typ = _type(event)
        if any(typ.startswith(prefix) for prefix in WORK_ANCHOR_PREFIXES):
            return True
    return False


def derive_terminal(events: list[dict[str, Any]]) -> str | None:
    """Terminal folding over the chain's own facts.

    Terminal outcomes dominate everything earlier: a merge completion, an
    applied cancellation, or a not-buildable intake verdict that closes the
    chain at the gate. Returns the terminal kind or None while the chain is
    live. Facts are examined in the chain's causal order; only valid events
    (as annotated by the projection) fold into terminal truth — the same
    honesty rule the work projection applies.
    """

    def valid(event: dict[str, Any]) -> bool:
        annotation = event.get("_projection")
        if isinstance(annotation, dict):
            return bool(annotation.get("valid", True))
        return True

    valid_events = [event for event in events if valid(event)]

    if any(_matches(_type(e), MERGE_COMPLETED_PREFIX) for e in valid_events):
        return "merged"
    if any(_matches(_type(e), CANCELLATION_APPLIED_PREFIX) for e in valid_events):
        return "cancelled"

    # Gate-terminal: the intake verdict said not-buildable and no pitch was
    # ever approved inside this chain — the work died at the gate.
    verdicts = [e for e in valid_events if _matches(_type(e), INTAKE_VERDICT_PREFIX)]
    if verdicts:
        latest = verdicts[-1]
        data = latest.get("data") if isinstance(latest.get("data"), dict) else {}
        verdict = data.get("verdict")
        if verdict == "not-buildable" and not any(
            _matches(_type(e), PITCH_APPROVED_PREFIX) for e in valid_events
        ):
            return "rejected-at-gate"
    return None


def derive_phase(events: list[dict[str, Any]]) -> str:
    """Derive the current lifecycle phase of one live work chain from its facts.

    The derivation is causal-order aware: audits affect phase only when they
    are caused by the latest implementation fact (the correction-loop rule
    already established in the work projection). Underivable states return
    "unknown" — honest degradation, never a guess.
    """

    valid_events = [
        e
        for e in events
        if not isinstance(e.get("_projection"), dict) or e["_projection"].get("valid", True)
    ]

    pitch_events = [e for e in valid_events if _matches(_type(e), PITCH_APPROVED_PREFIX)]
    submissions = [e for e in valid_events if _matches(_type(e), INTAKE_SUBMITTED_PREFIX)]
    verdicts = [e for e in valid_events if _matches(_type(e), INTAKE_VERDICT_PREFIX)]
    implementations = [
        e for e in valid_events if _matches(_type(e), IMPLEMENTATION_COMPLETED_PREFIX)
    ]
    merges = [e for e in valid_events if _matches(_type(e), MERGE_COMPLETED_PREFIX)]

    if merges:
        # Terminal chains are folded by derive_terminal; a merge inside a
        # supposedly live chain is contradictory evidence — degrade honestly.
        return "unknown"

    if implementations:
        latest_implementation = implementations[-1]
        data = latest_implementation.get("data") if isinstance(latest_implementation.get("data"), dict) else {}
        outcome = data.get("outcome")
        if outcome == "blocked":
            return "correction"
        if outcome == "completed":
            causation = latest_implementation.get("id")
            audits = [
                e
                for e in valid_events
                if _matches(_type(e), AUDIT_COMPLETED_PREFIX)
                and isinstance(e.get("causationid"), str)
                and isinstance(causation, str)
                and _same_uuid(e["causationid"], causation)
            ]
            if not audits:
                return "audit"
            latest_audit = audits[-1]
            audit_data = latest_audit.get("data") if isinstance(latest_audit.get("data"), dict) else {}
            verdict = audit_data.get("verdict")
            if verdict == "pass":
                return "merge"
            if verdict == "reject":
                return "correction"
            return "unknown"
        return "unknown"

    if pitch_events:
        return "build"

    if verdicts:
        latest = verdicts[-1]
        data = latest.get("data") if isinstance(latest.get("data"), dict) else {}
        if data.get("verdict") == "buildable":
            return "gatekeeper"
        # A buildable verdict never arrived; the terminal folder handles
        # not-buildable chains, so anything else here is underivable.
        return "unknown"

    if submissions:
        return "intake"

    return "unknown"


def _same_uuid(left: str, right: str) -> bool:
    import uuid as _uuid

    try:
        return _uuid.UUID(left) == _uuid.UUID(right)
    except (ValueError, AttributeError, TypeError):
        return False


def _chain_title(events: list[dict[str, Any]]) -> str | None:
    """Title from the chain's own facts: intake submission title or pitch title."""

    for event in events:
        if _matches(_type(event), PITCH_APPROVED_PREFIX):
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if isinstance(data.get("title"), str) and data["title"].strip():
                return data["title"]
    for event in events:
        if _matches(_type(event), INTAKE_SUBMITTED_PREFIX):
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if isinstance(data.get("title"), str) and data["title"].strip():
                return data["title"]
    return None


def _phase_entered_time(events: list[dict[str, Any]], phase: str) -> str | None:
    """Time the chain entered its current phase: the time of the fact that
    established the phase. Honest bound: returns the newest relevant fact time."""

    relevant_prefixes: tuple[str, ...]
    if phase == "intake":
        relevant_prefixes = (INTAKE_SUBMITTED_PREFIX,)
    elif phase == "gatekeeper":
        relevant_prefixes = (INTAKE_VERDICT_PREFIX,)
    elif phase == "build":
        relevant_prefixes = (PITCH_APPROVED_PREFIX,)
    elif phase == "audit":
        relevant_prefixes = (IMPLEMENTATION_COMPLETED_PREFIX,)
    elif phase in ("merge", "correction"):
        relevant_prefixes = (AUDIT_COMPLETED_PREFIX, IMPLEMENTATION_COMPLETED_PREFIX)
    else:
        relevant_prefixes = tuple()
    candidates = [
        str(e.get("time"))
        for e in events
        if e.get("time") and any(_matches(_type(e), p) for p in relevant_prefixes)
    ]
    if candidates:
        return sorted(candidates)[-1]
    times = sorted(str(e.get("time")) for e in events if e.get("time"))
    return times[-1] if times else None


def project_work_chains(
    events: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Project all work chains: live board rows plus terminal folding.

    Returns rows only for chains that are work chains by the mechanical
    anchor rule — heartbeat-only and telemetry-only groups never appear.
    """

    moment = now or datetime.now(timezone.utc)
    groups = group_by_correlation(events)
    rows: list[dict[str, Any]] = []
    for correlation_id, chain_events in sorted(groups.items()):
        if not is_work_chain(chain_events):
            continue
        terminal = derive_terminal(chain_events)
        phase = derive_phase(chain_events) if terminal is None else None
        entered = _phase_entered_time(chain_events, phase) if phase else None
        entered_dt = _parse_time(entered)
        times = sorted(str(e.get("time")) for e in chain_events if e.get("time"))
        rows.append(
            {
                "correlation_id": correlation_id,
                "title": _chain_title(chain_events),
                "target_repository": _chain_target_repository(chain_events),
                "terminal": terminal,
                "phase": phase,
                "phase_entered_at": entered,
                "time_in_phase_seconds": (
                    round(_seconds_between(entered_dt, moment), 1)
                    if entered_dt is not None and phase is not None
                    else None
                ),
                "event_count": len(chain_events),
                "first_time": times[0] if times else None,
                "last_time": times[-1] if times else None,
            }
        )
    live = [row for row in rows if row["terminal"] is None]
    terminal_rows = [row for row in rows if row["terminal"] is not None]
    live.sort(key=lambda row: str(row.get("last_time") or ""), reverse=True)
    terminal_rows.sort(key=lambda row: str(row.get("last_time") or ""), reverse=True)
    return {
        "chains": rows,
        "live": live,
        "terminal": terminal_rows,
    }


def _chain_target_repository(events: list[dict[str, Any]]) -> str | None:
    """Target repository from the chain's own facts, when derivable.

    Intake submissions carry it as a required routing field; pitch payloads
    do not. ``merge_conflict_redispatch_of`` chains inherit nothing here —
    absence is honest.
    """

    for event in events:
        if _matches(_type(event), INTAKE_SUBMITTED_PREFIX):
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if isinstance(data.get("target_repository"), str) and data["target_repository"].strip():
                return data["target_repository"]
    for event in events:
        if _matches(_type(event), IMPLEMENTATION_COMPLETED_PREFIX):
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if isinstance(data.get("repository"), str) and data["repository"].strip():
                return data["repository"]
    return None


def derive_lane_positions(live_rows: list[dict[str, Any]]) -> None:
    """Annotate live rows with per-target-repository lane position in place.

    Chains against the same target repository form a FIFO lane ordered by
    chain start time (the concurrency policy default is one active chain per
    repository). Position 1 means active; positions above 1 are queued behind
    ``position - 1`` other chains. Rows whose target repository is not
    derivable carry ``lane: null`` — honest absence, never a guess.
    """

    lanes: dict[str, list[dict[str, Any]]] = {}
    for row in live_rows:
        row["lane"] = None
        repository = row.get("target_repository")
        if repository:
            lanes.setdefault(repository, []).append(row)
    for repository in sorted(lanes):
        ordered = sorted(
            lanes[repository],
            key=lambda row: (str(row.get("first_time") or ""), row["correlation_id"]),
        )
        width = len(ordered)
        for index, row in enumerate(ordered, start=1):
            row["lane"] = {
                "target_repository": repository,
                "position": index,
                "lane_width": width,
                "queued_behind": index - 1,
            }


def project_actor_health(
    events: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    stale_after_seconds: float = DEFAULT_ACTOR_STALE_SECONDS,
) -> list[dict[str, Any]]:
    """Project liveness heartbeats as actor health signals — never as chains.

    Each heartbeat-carrying component yields one row: component identity,
    last-seen time, age in seconds, freshness, and the verbatim busy/idle
    status evidence the heartbeat carried.
    """

    moment = now or datetime.now(timezone.utc)
    latest: dict[str, dict[str, Any]] = {}
    for event in events:
        if not _matches(_type(event), LIVENESS_HEARTBEAT_PREFIX):
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        component = data.get("component") or event.get("actor") or "unknown"
        emitted = data.get("emitted_at_unix")
        key = str(component)
        current = latest.get(key)
        if current is None or (isinstance(emitted, (int, float)) and emitted > current.get("emitted_at_unix", 0)):
            if isinstance(emitted, (int, float)):
                latest[key] = {
                    "component": key,
                    "emitted_at_unix": float(emitted),
                    "status": data.get("status"),
                    "active_job_id": data.get("active_job_id"),
                    "probe_hold_active": bool(data.get("probe_hold")),
                    "event_time": event.get("time"),
                }
    rows = []
    now_unix = moment.timestamp()
    for key in sorted(latest):
        row = latest[key]
        age = round(now_unix - row["emitted_at_unix"], 1)
        rows.append(
            {
                "component": row["component"],
                "last_seen_unix": row["emitted_at_unix"],
                "age_seconds": age,
                "fresh": age <= stale_after_seconds,
                "status": row["status"],
                "active_job_id": row["active_job_id"],
                "probe_hold_active": row["probe_hold_active"],
            }
        )
    return rows


def derive_exceptions(
    *,
    live_rows: list[dict[str, Any]],
    actor_rows: list[dict[str, Any]],
    open_interventions: list[dict[str, Any]],
    invalid_message_count: int,
    now: datetime | None = None,
    stall_threshold_seconds: float = DEFAULT_STALL_THRESHOLD_SECONDS,
    stale_after_seconds: float = DEFAULT_ACTOR_STALE_SECONDS,
) -> dict[str, Any]:
    """Exception-first fold: what requires attention right now.

    Every exception is derived from bus facts only: pending interventions,
    stalled chains, stale actor heartbeats, silent actors (no heartbeat ever
    observed while work is in flight), probe holds, and invalid bus messages.

    Stall judgment considers lane position, per the pitch: chains queued
    behind other chains in their lane (lane position > 1) are silent by
    design — the lane leader owns the executor — so their silence is queue
    discipline, not a stall. Only lane-active chains (position 1) and chains
    whose lane cannot be derived are stall-judged. ``derive_lane_positions``
    must run over ``live_rows`` before this function (ops does so).
    """

    moment = now or datetime.now(timezone.utc)

    stalled = []
    for row in live_rows:
        lane = row.get("lane")
        if isinstance(lane, dict) and lane.get("position", 1) > 1:
            # Queued behind other chains in its lane: silence is expected.
            continue
        last_dt = _parse_time(row.get("last_time"))
        age = _seconds_between(last_dt, moment)
        if age is not None and age > stall_threshold_seconds:
            stalled.append(
                {
                    "correlation_id": row["correlation_id"],
                    "title": row.get("title"),
                    "phase": row.get("phase"),
                    "silent_for_seconds": round(age, 1),
                }
            )

    stale_actors = [
        {
            "component": row["component"],
            "last_seen_unix": row["last_seen_unix"],
            "silent_for_seconds": row["age_seconds"],
        }
        for row in actor_rows
        if not row["fresh"]
    ]

    probe_holds = [
        {"component": row["component"], "active_job_id": row.get("active_job_id")}
        for row in actor_rows
        if row.get("probe_hold_active")
    ]

    interventions = [
        {
            "intervention_id": item.get("intervention_id"),
            "correlation_id": item.get("correlationid"),
            "summary": item.get("summary"),
            "since": item.get("time"),
        }
        for item in open_interventions
    ]

    exceptions: dict[str, Any] = {}
    if interventions:
        exceptions["pending_interventions"] = interventions
    if stalled:
        exceptions["stalled_chains"] = stalled
    if stale_actors:
        exceptions["stale_actors"] = stale_actors
    if probe_holds:
        exceptions["probe_holds"] = probe_holds
    if invalid_message_count:
        exceptions["invalid_bus_messages"] = {"count": invalid_message_count}

    count = (
        len(interventions) + len(stalled) + len(stale_actors) + len(probe_holds) + (1 if invalid_message_count else 0)
    )
    return {
        "attention_required": count > 0,
        "exception_count": count,
        "exceptions": exceptions,
    }
