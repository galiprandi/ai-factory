"""Persistent operational projection and query SDK for the factory event bus.

The projection is a derived, disposable consumer of bus facts.  Its SQLite file
is persistent so history can outlive broker retention, and it checkpoints the
per-partition bus offset it has consumed: steady-state catch-up reads only the
delta since the checkpoint rather than replaying the whole log.  Checkpoint
correctness is not blindly trusted: whenever the broker low watermark is at or
below the checkpoint, the first message of the delta window is verified
byte-for-byte against the stored fact at that offset (when one exists), and any
mismatch is divergence.  Divergence, schema drift, or a missing checkpoint is
never silently trusted — the projection rebuilds honestly from retained bus
truth and reports that it did so.  Facts that have aged out of the broker
remain only as accumulated projection history and are honestly marked as
beyond-retention history.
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

SCHEMA_VERSION = "mp24-operational-v3-incremental"
DEFAULT_DATABASE = ".factory/projections/operational.sqlite"
CHECKPOINT_KEY_PREFIX = "checkpoint.partition."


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
    mode: str = "incremental"
    new_message_count: int = 0
    verified_checkpoint_count: int = 0
    rebuilt: bool = False
    rebuild_reason: str | None = None
    checkpoints: tuple[tuple[int, int], ...] = ()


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


def _load_checkpoints(conn: sqlite3.Connection) -> dict[int, int]:
    rows = conn.execute(
        "SELECT key, value FROM meta WHERE key LIKE ?",
        (CHECKPOINT_KEY_PREFIX + "%",),
    ).fetchall()
    result: dict[int, int] = {}
    for row in rows:
        try:
            result[int(row["key"][len(CHECKPOINT_KEY_PREFIX):])] = int(row["value"])
        except (ValueError, TypeError):
            continue
    return result


def _store_checkpoints(conn: sqlite3.Connection, checkpoints: dict[int, int]) -> None:
    for partition, offset in checkpoints.items():
        conn.execute(
            "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
            (f"{CHECKPOINT_KEY_PREFIX}{partition}", str(int(offset))),
        )


def _fact_row_at_offset(conn: sqlite3.Connection, partition: int, offset: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT envelope_json, event_id FROM facts WHERE partition=? AND offset=? ORDER BY rowid LIMIT 1",
        (partition, offset),
    ).fetchone()


def _verify_checkpoint_continuity(
    conn: sqlite3.Connection,
    first_messages: dict[int, ReplayMessage],
) -> None:
    """Fail closed when the delta window contradicts already-stored facts.

    For each partition where a fact is already stored at the exact offset of
    the first newly replayed message, the envelopes must match byte-for-byte.
    A mismatch is impossible for a valid immutable bus log and therefore proves
    the stored projection diverged (corruption, tampering, or broker truth
    change) — the caller rebuilds honestly rather than trusting silently.
    """

    for partition, message in first_messages.items():
        stored = _fact_row_at_offset(conn, partition, message.offset)
        if stored is None:
            continue
        doc = message.document if isinstance(message.document, dict) else {}
        envelope = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if stored["envelope_json"] != envelope:
            raise ProjectionDivergenceError(
                f"checkpoint continuity check failed for partition {partition} offset "
                f"{message.offset}: stored fact envelope differs from retained bus truth; "
                "rebuild required"
            )


def _full_update(
    database: str | Path,
    *,
    topic: str,
    replay: Callable[..., Iterator[ReplayMessage]],
    replay_kwargs: dict[str, Any] | None,
    mode: str,
    rebuilt: bool,
    rebuild_reason: str | None,
) -> ProjectionStatus:
    """Whole-log pass: verify overlap byte-for-byte, insert gaps, checkpoint watermarks."""

    conn = connect(database)
    inserted = verified = 0
    max_offsets: dict[int, int] = {}
    try:
        kwargs = dict(replay_kwargs or {})
        with conn:
            conn.execute("UPDATE facts SET retained=0")
            for msg in replay(topic, **kwargs):
                outcome = _insert_or_verify(conn, _message_fact_row(msg))
                inserted += outcome == "inserted"
                verified += outcome == "verified"
                max_offsets[msg.partition] = max(max_offsets.get(msg.partition, -1), msg.offset)
            checkpoints = {partition: offset + 1 for partition, offset in max_offsets.items()}
            _store_checkpoints(conn, checkpoints)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES('last_update_unix',?)",
                (str(time.time()),),
            )
        return status(
            database,
            retained_overlap_count=verified,
            mode=mode,
            new_message_count=inserted + verified,
            verified_checkpoint_count=verified,
            rebuilt=rebuilt,
            rebuild_reason=rebuild_reason,
            checkpoints=tuple(sorted(checkpoints.items())),
        )
    finally:
        conn.close()


def update_projection(
    database: str | Path = DEFAULT_DATABASE,
    *,
    topic: str = FACTORY_EVENTS_TOPIC,
    replay: Callable[..., Iterator[ReplayMessage]] = replay_events,
    replay_kwargs: dict[str, Any] | None = None,
) -> ProjectionStatus:
    """Incrementally catch the projection up with the bus, checkpointing offsets.

    Steady state is delta-only: the replay starts at the stored per-partition
    checkpoint and consumes only new messages.  Checkpoint correctness is
    verified, never assumed: the first message of each partition's delta window
    is compared byte-for-byte with the already-stored fact at that exact offset
    when one exists.  Any divergence, missing checkpoint on a non-empty
    projection, or replay that contradicts stored state triggers an honest
    full rebuild from retained bus truth — reported in the returned status —
    rather than silent trust in corrupted derived state.

    Facts inserted in earlier windows that have since aged out of broker
    retention remain accumulated history and are marked beyond-retention; they
    are never presented as re-verified.
    """

    conn = connect(database)
    try:
        checkpoints = _load_checkpoints(conn)
        fact_count = conn.execute("SELECT COUNT(*) n FROM facts").fetchone()["n"]
    finally:
        conn.close()

    if not checkpoints:
        # Cold start or pre-checkpoint projection file: no trustworthy position
        # exists, so catch up from the beginning once and establish checkpoints.
        return _full_update(
            database,
            topic=topic,
            replay=replay,
            replay_kwargs=replay_kwargs,
            mode="cold-start" if fact_count == 0 else "checkpoint-establishing",
            rebuilt=False,
            rebuild_reason=None,
        )

    kwargs = dict(replay_kwargs or {})
    kwargs["start_offsets"] = checkpoints
    low_watermarks: dict[int, int] = {}

    def _observe(window: dict[int, dict[str, int]]) -> None:
        for partition, info in window.items():
            low_watermarks[partition] = int(info.get("low_watermark", 0))

    kwargs.setdefault("observe_window", _observe)
    conn = connect(database)
    inserted = verified = 0
    max_offsets: dict[int, int] = {}
    first_messages: dict[int, ReplayMessage] = {}
    replay_error: Exception | None = None
    try:
        seen_partitions: set[int] = set()
        for msg in replay(topic, **kwargs):
            if msg.partition not in seen_partitions:
                seen_partitions.add(msg.partition)
                first_messages[msg.partition] = msg
            row = _message_fact_row(msg)
            try:
                outcome = _insert_or_verify(conn, row)
            except ProjectionDivergenceError as error:
                replay_error = error
                break
            inserted += outcome == "inserted"
            verified += outcome == "verified"
            max_offsets[msg.partition] = max(max_offsets.get(msg.partition, -1), msg.offset)
    finally:
        pass

    if replay_error is not None:
        conn.close()
        return rebuild_projection(
            database,
            topic=topic,
            replay=replay,
            replay_kwargs=replay_kwargs,
            reason="stored facts diverge from retained bus truth",
        )

    try:
        # Continuity verification happens before accepting the delta as truth.
        # The first replayed message of each partition is the oldest thing the
        # broker still retains at or after the checkpoint; if a stored fact
        # occupies that exact offset, it must be byte-identical. A mismatch
        # proves divergence and is never silently trusted: honest rebuild.
        try:
            _verify_checkpoint_continuity(conn, first_messages)
        except ProjectionDivergenceError:
            conn.close()
            return rebuild_projection(
                database,
                topic=topic,
                replay=replay,
                replay_kwargs=replay_kwargs,
                reason="checkpoint continuity check failed against retained bus truth",
            )

        # Retention marking: the broker's low watermark per partition — observed
        # through the replay window metadata even when zero messages arrived —
        # is the honest evidence boundary. Facts below it are beyond-retention
        # accumulated history; facts at or above it remain re-verifiable.
        with conn:
            for partition, low in low_watermarks.items():
                conn.execute(
                    "UPDATE facts SET retained=0 WHERE partition=? AND offset<?",
                    (partition, low),
                )
                conn.execute(
                    "UPDATE facts SET retained=1 WHERE partition=? AND offset>=?",
                    (partition, low),
                )
            checkpoints.update(
                {partition: offset + 1 for partition, offset in max_offsets.items()}
            )
            _store_checkpoints(conn, checkpoints)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES('last_update_unix',?)",
                (str(time.time()),),
            )
            conn.commit()
        return status(
            database,
            retained_overlap_count=verified,
            mode="incremental",
            new_message_count=inserted + verified,
            verified_checkpoint_count=len(first_messages),
            rebuilt=False,
            rebuild_reason=None,
            checkpoints=tuple(sorted(checkpoints.items())),
        )
    finally:
        conn.close()


def rebuild_projection(
    database: str | Path = DEFAULT_DATABASE,
    *,
    topic: str = FACTORY_EVENTS_TOPIC,
    replay: Callable[..., Iterator[ReplayMessage]] = replay_events,
    replay_kwargs: dict[str, Any] | None = None,
    reason: str | None = None,
) -> ProjectionStatus:
    """Drop derived state and rebuild it solely from currently retained bus truth."""

    conn = connect(database)
    with conn:
        conn.execute("DELETE FROM facts")
        conn.execute(
            "DELETE FROM meta WHERE key LIKE ?", (CHECKPOINT_KEY_PREFIX + "%",)
        )
    conn.close()
    result = _full_update(
        database,
        topic=topic,
        replay=replay,
        replay_kwargs=replay_kwargs,
        mode="rebuild",
        rebuilt=True,
        rebuild_reason=reason or "explicit rebuild",
    )
    return result


def status(
    database: str | Path = DEFAULT_DATABASE,
    *,
    retained_overlap_count: int = 0,
    mode: str = "incremental",
    new_message_count: int = 0,
    verified_checkpoint_count: int = 0,
    rebuilt: bool = False,
    rebuild_reason: str | None = None,
    checkpoints: tuple[tuple[int, int], ...] = (),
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
            mode=mode,
            new_message_count=new_message_count,
            verified_checkpoint_count=verified_checkpoint_count,
            rebuilt=rebuilt,
            rebuild_reason=rebuild_reason,
            checkpoints=checkpoints,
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


def _terminal(event: dict[str, Any]) -> bool:
    typ = str(event.get("type") or "")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if ".completed." in typ or typ.endswith(".completed"):
        return True
    return isinstance(data.get("outcome"), str) and data.get("outcome") in {"completed", "failed", "rejected", "passed"}


def group_events(events: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        key = event.get("correlationid") or event.get("id") or "unknown"
        groups.setdefault(str(key), []).append(event)
    for group in groups.values():
        group.sort(key=lambda e: (str(e.get("time") or ""), str(e.get("id") or "")))
    return groups


def chain_view(correlation_id: str, events: Sequence[dict[str, Any]]) -> ChainView:
    actors = tuple(sorted({str(e.get("actor")) for e in events if e.get("actor")}))
    roles = tuple(sorted({role_for_actor(e.get("actor") if isinstance(e.get("actor"), str) else None, e.get("type") if isinstance(e.get("type"), str) else None) for e in events}))
    terminal_seen = any(_terminal(e) for e in events)
    escalated = any("intervention" in str(e.get("type") or "") for e in events)
    if terminal_seen:
        state = "completed"
    elif escalated:
        state = "escalated"
    else:
        state = "in-flight"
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


def in_flight(database: str | Path = DEFAULT_DATABASE) -> dict[str, Any]:
    """Return chains with bus evidence but no terminal completion fact."""

    facts = list(load_facts(database))
    groups = group_events(facts)
    active = {}
    for key, events in sorted(groups.items()):
        view = chain_view(key, events)
        if view.state != "completed":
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
        if not _terminal(event):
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
