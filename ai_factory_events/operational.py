"""Persistent operational projection and query SDK for the factory event bus.

The projection is a derived, disposable consumer of bus facts.  Its SQLite file
is persistent so history can outlive broker retention, but every retained bus
message is replayed on update and overlap is verified byte-for-byte against the
stored fact.  A mismatch is divergence and fails closed; rebuilding from the
currently retained log yields equivalent state for the retained window.  Facts
that have aged out of the broker remain only as accumulated projection history
and are honestly marked as beyond-retention history.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

from ai_factory_events.consumption import ReplayMessage, replay_events
from ai_factory_events.errors import EventSdkError
from ai_factory_events.publishing import FACTORY_EVENTS_TOPIC

SCHEMA_VERSION = "mp24-operational-v2"
DEFAULT_DATABASE = ".factory/projections/operational.sqlite"


class ProjectionDivergenceError(EventSdkError):
    """Stored projection state contradicts retained bus truth."""


class ProjectionError(EventSdkError):
    """Operational projection failure."""


@dataclass(frozen=True)
class ProjectionStatus:
    database: str
    fact_count: int
    retained_overlap_count: int
    first_time: str | None
    last_time: str | None
    rebuildable_within_retention: bool


@dataclass(frozen=True)
class ChainView:
    correlation_id: str
    state: str
    actors: tuple[str, ...]
    roles: tuple[str, ...]
    events: tuple[dict[str, Any], ...]
    first_time: str | None
    last_time: str | None


def connect(database: str | Path) -> sqlite3.Connection:
    path = Path(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS facts (
          event_id TEXT PRIMARY KEY,
          topic TEXT NOT NULL,
          partition INTEGER NOT NULL,
          offset INTEGER NOT NULL,
          type TEXT,
          time TEXT,
          actor TEXT,
          correlation_id TEXT,
          causation_id TEXT,
          envelope_json TEXT NOT NULL,
          valid INTEGER NOT NULL,
          validation_codes TEXT NOT NULL,
          decode_error TEXT,
          first_seen_unix REAL NOT NULL,
          retained INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS facts_time_idx ON facts(time);
        CREATE INDEX IF NOT EXISTS facts_correlation_idx ON facts(correlation_id);
        CREATE INDEX IF NOT EXISTS facts_actor_idx ON facts(actor);
        """
    )
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row is not None and row[0] != SCHEMA_VERSION:
        # Derived state is disposable by design: schema evolution drops and
        # rebuilds from bus truth rather than migrating derived rows.
        conn.executescript("DELETE FROM facts;")
    conn.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)",
        (SCHEMA_VERSION,),
    )
    conn.commit()


def _message_fact_row(msg: ReplayMessage) -> tuple[Any, ...]:
    doc = msg.document if isinstance(msg.document, dict) else {}
    envelope = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return (
        str(doc.get("id") or f"malformed:{msg.topic}:{msg.partition}:{msg.offset}"),
        msg.topic,
        msg.partition,
        msg.offset,
        doc.get("type") if isinstance(doc.get("type"), str) else None,
        doc.get("time") if isinstance(doc.get("time"), str) else None,
        doc.get("actor") if isinstance(doc.get("actor"), str) else None,
        doc.get("correlationid") if isinstance(doc.get("correlationid"), str) else None,
        doc.get("causationid") if isinstance(doc.get("causationid"), str) else None,
        envelope,
        1 if msg.is_valid else 0,
        json.dumps(list(msg.validation.failure_codes), separators=(",", ":")),
        msg.decode_error,
        time.time(),
    )


def _insert_or_verify(conn: sqlite3.Connection, row: tuple[Any, ...]) -> str:
    existing = conn.execute(
        "SELECT topic,partition,offset,envelope_json,valid FROM facts WHERE event_id=?",
        (row[0],),
    ).fetchone()
    if existing is None:
        conn.execute(
            """INSERT INTO facts(event_id,topic,partition,offset,type,time,actor,
               correlation_id,causation_id,envelope_json,valid,validation_codes,
               decode_error,first_seen_unix,retained)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
            row,
        )
        return "inserted"
    if (
        existing["topic"] != row[1]
        or int(existing["partition"]) != int(row[2])
        or int(existing["offset"]) != int(row[3])
        or existing["envelope_json"] != row[9]
    ):
        raise ProjectionDivergenceError(
            f"projection diverged from bus truth for event {row[0]}: stored "
            f"{existing['topic']}:{existing['partition']}:{existing['offset']} does not match "
            f"retained {row[1]}:{row[2]}:{row[3]} or stored envelope differs; rebuild required"
        )
    conn.execute("UPDATE facts SET retained=1 WHERE event_id=?", (row[0],))
    return "verified"


def update_projection(
    database: str | Path = DEFAULT_DATABASE,
    *,
    topic: str = FACTORY_EVENTS_TOPIC,
    replay: Callable[..., Iterator[ReplayMessage]] = replay_events,
    replay_kwargs: dict[str, Any] | None = None,
) -> ProjectionStatus:
    """Replay retained bus truth, insert new facts, and verify overlapping facts.

    Because insertion is keyed by immutable event id and overlap is verified,
    repeated catch-up is idempotent.  The projection never administers or
    mutates the bus and is outside every actor critical path.
    """

    conn = connect(database)
    inserted = verified = 0
    try:
        kwargs = dict(replay_kwargs or {})
        with conn:
            conn.execute("UPDATE facts SET retained=0")
            for msg in replay(topic, **kwargs):
                outcome = _insert_or_verify(conn, _message_fact_row(msg))
                inserted += outcome == "inserted"
                verified += outcome == "verified"
            conn.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES('last_update_unix',?)",
                (str(time.time()),),
            )
        return status(database, retained_overlap_count=verified)
    finally:
        conn.close()


def rebuild_projection(
    database: str | Path = DEFAULT_DATABASE,
    *,
    topic: str = FACTORY_EVENTS_TOPIC,
    replay: Callable[..., Iterator[ReplayMessage]] = replay_events,
    replay_kwargs: dict[str, Any] | None = None,
) -> ProjectionStatus:
    """Drop derived state and rebuild it solely from currently retained bus truth."""

    conn = connect(database)
    with conn:
        conn.execute("DELETE FROM facts")
    conn.close()
    return update_projection(database, topic=topic, replay=replay, replay_kwargs=replay_kwargs)


def status(
    database: str | Path = DEFAULT_DATABASE,
    *,
    retained_overlap_count: int = 0,
) -> ProjectionStatus:
    conn = connect(database)
    try:
        row = conn.execute(
            "SELECT COUNT(*) n, MIN(time) first_time, MAX(time) last_time FROM facts"
        ).fetchone()
        first = row["first_time"]
        return ProjectionStatus(
            database=str(database),
            fact_count=int(row["n"]),
            retained_overlap_count=retained_overlap_count,
            first_time=first,
            last_time=row["last_time"],
            rebuildable_within_retention=True,
        )
    finally:
        conn.close()


def load_facts(database: str | Path = DEFAULT_DATABASE) -> tuple[dict[str, Any], ...]:
    conn = connect(database)
    try:
        rows = conn.execute(
            "SELECT envelope_json, valid, validation_codes, decode_error, retained FROM facts ORDER BY time, event_id"
        ).fetchall()
        result = []
        for row in rows:
            doc = json.loads(row["envelope_json"])
            doc["_projection"] = {
                "valid": bool(row["valid"]),
                "validation_codes": json.loads(row["validation_codes"]),
                "decode_error": row["decode_error"],
                "retained_in_broker": bool(row["retained"]),
                "history_note": (
                    None
                    if row["retained"]
                    else "beyond current broker retention: accumulated projection history, not re-verifiable against the bus"
                ),
            }
            result.append(doc)
        return tuple(result)
    finally:
        conn.close()


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _in_range(event: dict[str, Any], start: str | None, end: str | None) -> bool:
    moment = _parse_time(event.get("time") if isinstance(event.get("time"), str) else None)
    if moment is None:
        return start is None and end is None
    start_dt = _parse_time(start)
    end_dt = _parse_time(end)
    return (start_dt is None or moment >= start_dt) and (end_dt is None or moment <= end_dt)


def role_for_actor(actor: str | None, event_type: str | None = None) -> str:
    """Infer a role label only from evidence; no pipeline topology is encoded."""

    if actor and ":" in actor:
        tail = actor.rsplit(":", 1)[-1]
        return tail or actor
    if actor:
        return actor
    if event_type:
        parts = event_type.split(".")
        if len(parts) >= 3:
            return parts[-2]
    return "unknown"


def _completion(event: dict[str, Any]) -> bool:
    """True when the event is the terminal bus-visible fact of one actor job.

    Job-completion facts are per-job evidence, not chain lifecycle state:
    implementation.completed, audit.completed, merge.completed, and
    provisioner.reconcile_completed each close exactly one actor execution.
    Whether the surrounding correlation chain continues is decided by
    :func:`chain_state` — several completion facts (implementation, audit)
    are mid-chain facts whose emission triggers the next pipeline stage.
    """

    typ = str(event.get("type") or "")
    return ".completed." in typ or typ.endswith(".completed")


def _is_merge_completed(event: dict[str, Any]) -> bool:
    return str(event.get("type") or "").startswith("ai_factory.merge.completed.")


def group_events(events: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        key = event.get("correlationid") or event.get("id") or "unknown"
        groups.setdefault(str(key), []).append(event)
    for group in groups.values():
        group.sort(key=lambda e: (str(e.get("time") or ""), str(e.get("id") or "")))
    return groups


def _is_intervention_requested(event: dict[str, Any]) -> bool:
    return str(event.get("type") or "").startswith("ai_factory.human_intervention.requested.")


def _is_intervention_resolved(event: dict[str, Any]) -> bool:
    return str(event.get("type") or "").startswith("ai_factory.human_intervention.resolved.")


def _is_cancellation_applied(event: dict[str, Any]) -> bool:
    return str(event.get("type") or "").startswith("ai_factory.work_cancellation.applied.")


def _is_not_buildable_verdict(event: dict[str, Any]) -> bool:
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    return (
        str(event.get("type") or "").startswith("ai_factory.intake.verdict_recorded.")
        and data.get("verdict") == "not-buildable"
    )


def _is_reconcile_completed(event: dict[str, Any]) -> bool:
    return str(event.get("type") or "").startswith("ai_factory.provisioner.reconcile_completed.")


def chain_state(events: Sequence[dict[str, Any]]) -> str:
    """Fold a chain's bus facts into exactly one lifecycle state.

    Terminal states are derived from terminal facts already emitted today:

    - ``cancelled``: a work_cancellation.applied fact exists — the contract
      names it the terminal operator-cancelled state for the work;
    - ``rejected``: an intake verdict_recorded fact with verdict
      ``not-buildable`` exists — the intake chain ended without any build;
    - ``completed``: a merge.completed fact exists — the chain's terminal
      merge fact per its contract;
    - ``escalated``: an intervention was requested and no resolving fact
      exists yet — live work waiting on a human;
    - ``in-flight``: bus evidence exists and none of the above.

    Per-job completion facts are *not* chain-terminal: implementation.completed
    and audit.completed close one actor execution but the chain continues
    (the dispatcher triggers the auditor on implementation.completed and the
    merger on audit.completed), so a chain whose latest stage is implementation
    or audit completion remains genuinely in-flight.
    """

    if any(_is_cancellation_applied(e) for e in events):
        return "cancelled"
    if any(_is_not_buildable_verdict(e) for e in events):
        return "rejected"
    if any(_is_merge_completed(e) for e in events):
        return "completed"
    if events and all(
        str(e.get("type") or "").startswith("ai_factory.provisioner.reconcile_") for e in events
    ) and any(_is_reconcile_completed(e) for e in events):
        # A pure reconcile pass is the terminal fact of its own control-plane
        # correlation chain: the reconcile machinery emits started/completed as
        # one closed pass and nothing can follow on that chain.
        return "completed"
    resolved_ids = {str(e.get("causationid")) for e in events if _is_intervention_resolved(e)}
    escalated = any(
        _is_intervention_requested(e) and str(e.get("id")) not in resolved_ids for e in events
    )
    return "escalated" if escalated else "in-flight"


def chain_view(correlation_id: str, events: Sequence[dict[str, Any]]) -> ChainView:
    actors = tuple(sorted({str(e.get("actor")) for e in events if e.get("actor")}))
    roles = tuple(sorted({role_for_actor(e.get("actor") if isinstance(e.get("actor"), str) else None, e.get("type") if isinstance(e.get("type"), str) else None) for e in events}))
    state = chain_state(events)
    return ChainView(
        correlation_id=correlation_id,
        state=state,
        actors=actors,
        roles=roles,
        events=tuple(events),
        first_time=next((str(e.get("time")) for e in events if e.get("time")), None),
        last_time=next((str(e.get("time")) for e in reversed(events) if e.get("time")), None),
    )


def query_range(
    database: str | Path = DEFAULT_DATABASE,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """Query projected operational history in an inclusive UTC date/time range."""

    facts = [e for e in load_facts(database) if _in_range(e, start, end)]
    groups = group_events(facts)
    chains = {key: chain_view(key, value) for key, value in sorted(groups.items())}
    return {
        "window": {"start": start, "end": end},
        "chain_count": len(chains),
        "event_count": len(facts),
        "actors": topology(facts),
        "chains": {key: _chain_json(view) for key, view in chains.items()},
        "visibility_note": "Bus-derived visibility only: a running actor emits no intermediate bus facts, so work between trigger and completion may be invisible until a completion fact exists.",
    }


TERMINAL_STATES = frozenset({"completed", "cancelled", "rejected"})


def in_flight(database: str | Path = DEFAULT_DATABASE) -> dict[str, Any]:
    """Return chains with bus evidence but no terminal fact.

    Escalated chains (open human intervention, not terminally resolved) are
    still live work and remain on the board labelled ``escalated``.
    """

    facts = list(load_facts(database))
    groups = group_events(facts)
    active = {}
    for key, events in sorted(groups.items()):
        view = chain_view(key, events)
        if view.state not in TERMINAL_STATES:
            active[key] = _chain_json(view)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "chain_count": len(active),
        "actors": topology(facts),
        "chains": active,
        "visibility_note": "Live means live according to bus facts. Actor-internal progress is not on the bus; absence of completion is the only honest in-flight signal.",
    }


def get_chain(database: str | Path, correlation_id: str) -> dict[str, Any] | None:
    facts = list(load_facts(database))
    groups = group_events(facts)
    events = groups.get(correlation_id)
    if events is None:
        return None
    return _chain_json(chain_view(correlation_id, events))


def topology(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Derive actors and causal edges entirely from observed event evidence."""

    actors: dict[str, dict[str, Any]] = {}
    edges: dict[str, int] = {}
    for event in events:
        actor = event.get("actor") if isinstance(event.get("actor"), str) else None
        if actor:
            entry = actors.setdefault(actor, {"actor": actor, "roles": set(), "event_count": 0, "event_types": set()})
            entry["event_count"] += 1
            entry["roles"].add(role_for_actor(actor, event.get("type") if isinstance(event.get("type"), str) else None))
            if event.get("type"):
                entry["event_types"].add(str(event.get("type")))
        causation = event.get("causationid")
        correlation = event.get("correlationid") or event.get("id")
        if causation and correlation:
            edge = f"{causation} -> {event.get('id')}"
            edges[edge] = edges.get(edge, 0) + 1
    return {
        "actors": [
            {
                "actor": actor,
                "roles": sorted(value["roles"]),
                "event_count": value["event_count"],
                "event_types": sorted(value["event_types"]),
            }
            for actor, value in sorted(actors.items())
        ],
        "causal_edges": sorted(edges),
    }



def jobs_for_events(events: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Derive bus-visible job observations without inventing internal progress.

    The current factory contract emits completion facts only; there are no
    job-started or heartbeat facts.  A job row therefore represents the
    terminal bus-visible evidence of one actor execution.  Its metadata is
    exposed verbatim when the emitting actor supplied it.  This honesty bound
    is part of the MP-24 surface rather than hidden by synthetic job state.
    """

    jobs = []
    for event in events:
        if not _completion(event):
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        jobs.append(
            {
                "evidence_event_id": event.get("id"),
                "actor": event.get("actor"),
                "role": role_for_actor(
                    event.get("actor") if isinstance(event.get("actor"), str) else None,
                    event.get("type") if isinstance(event.get("type"), str) else None,
                ),
                "completion_type": event.get("type"),
                "time": event.get("time"),
                "outcome": data.get("outcome", data.get("verdict", "recorded")),
                "acp_session_metadata": data.get("acp_session_metadata"),
                "visibility": "terminal-completion-only",
            }
        )
    return jobs


def _chain_json(view: ChainView) -> dict[str, Any]:
    return {
        "correlation_id": view.correlation_id,
        "state": view.state,
        "actors": list(view.actors),
        "roles": list(view.roles),
        "first_time": view.first_time,
        "last_time": view.last_time,
        "jobs": jobs_for_events(view.events),
        "events": [
            {
                "id": e.get("id"),
                "type": e.get("type"),
                "time": e.get("time"),
                "actor": e.get("actor"),
                "causationid": e.get("causationid"),
                "data": e.get("data"),
                "projection": e.get("_projection"),
            }
            for e in view.events
        ],
    }
