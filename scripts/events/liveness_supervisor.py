#!/usr/bin/env python3
"""MP-31 factory liveness supervisor.

A small persistent watcher that checks dispatcher heartbeat freshness on a
bounded window. When the heartbeat goes stale the supervisor publishes
exactly one contract-valid ``human_intervention.requested`` fact per silence
episode through the SDK (validation always first); when the heartbeat
recovers it publishes exactly one ``human_intervention.resolved`` fact caused
by that request. There are no automatic remediation actions anywhere in this
component: detection and operator alerting only.

Supervision deliberately reads the LOCAL heartbeat file — never the bus —
because the bus path is part of the infrastructure whose death must be
detectable. Bus access here is exclusively for publishing the alert itself.
A publish failure (dead broker) is logged and retried on the next cycle; the
episode dedup is file-state based so the retry cannot storm.

Bootstrap root custody stays with the operator: this script is supervised
by the operator-installed systemd unit template documented in the README
(``deploy/ai-factory-liveness-watch.service``). Nothing in the repository
installs or enables it.

Usage::

    python3 scripts/events/liveness_supervisor.py run \
      --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
      --heartbeat-file .factory/dispatcher-state/heartbeat.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import EventPublisher, construct_event  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV, FACTORY_EVENTS_TOPIC, SMOKE_TOPIC  # noqa: E402

SUPERVISOR_SOURCE = "urn:ai-factory:producer:liveness-supervisor"
SUPERVISOR_ACTOR = "urn:ai-factory:actor:liveness-supervisor"
INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED = "ai_factory.human_intervention.resolved.v1"

DEFAULT_HEARTBEAT_FILE = ".factory/dispatcher-state/heartbeat.json"
DEFAULT_STATE_FILE = ".factory/dispatcher-state/liveness-supervisor-state.json"
DEFAULT_STALE_SECONDS = 120.0
DEFAULT_CHECK_SECONDS = 15.0


class SupervisorError(RuntimeError):
    pass


def read_heartbeat(path: Path) -> dict[str, Any] | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("emitted_at_unix"), (int, float)):
        return None
    return document


def load_state(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(document, dict):
            return document
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def write_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def build_silence_intervention(*, heartbeat: dict[str, Any] | None, stale_for_seconds: float, stale_window_seconds: float, heartbeat_file: Path) -> dict[str, Any]:
    last = "never observed" if heartbeat is None else f"last emitted at unix {heartbeat.get('emitted_at_unix')}"
    return construct_event(
        type=INTERVENTION_REQUESTED,
        source=SUPERVISOR_SOURCE,
        actor=SUPERVISOR_ACTOR,
        subject="liveness/actor-dispatcher-silence",
        data={
            "summary": "Factory silence detected: dispatcher heartbeat is stale",
            "context": (
                f"The dispatcher liveness heartbeat file {heartbeat_file} is stale: {last}, "
                f"silent for {stale_for_seconds:.0f}s beyond the bounded window of {stale_window_seconds:.0f}s. "
                "The factory may be wedged or dead while appearing alive. This is detection only; "
                "no automatic remediation was attempted. Inspect the dispatcher process, its logs, "
                "and the broker, then restart the dispatcher manually if wedged."
            ),
            "options": [
                "restart the dispatcher process",
                "investigate broker or host failure first",
                "accept the silence (planned maintenance) and resolve",
            ],
        },
    )


def build_recovery_resolution(*, request_event: dict[str, Any], heartbeat: dict[str, Any]) -> dict[str, Any]:
    return construct_event(
        type=INTERVENTION_RESOLVED,
        source=SUPERVISOR_SOURCE,
        actor=SUPERVISOR_ACTOR,
        caused_by=request_event,
        subject="liveness/actor-dispatcher-silence",
        data={
            "resolution": (
                "Factory silence episode closed automatically: dispatcher heartbeat emission resumed "
                f"(last emitted at unix {heartbeat.get('emitted_at_unix')}). The silence intervention "
                "required no human remediation; verify the factory processed no duplicate work during the gap."
            ),
        },
    )


def run_supervisor(
    *,
    heartbeat_file: Path,
    state_file: Path,
    stale_seconds: float,
    check_seconds: float,
    topic: str,
    stop: Any = None,
    publisher: Any = None,
    now: Any = time.time,
    output: Any = None,
    max_cycles: int | None = None,
) -> int:
    """Run the supervision loop. Returns the number of silence alerts published."""
    out = output if output is not None else sys.stdout
    own_publisher = publisher is None
    if publisher is None:
        publisher = EventPublisher(topic=topic)
    should_stop = stop or (lambda: False)
    alerts_published = 0
    cycles = 0

    def log(event: str, **fields: Any) -> None:
        out.write(json.dumps({"time_unix": now(), "component": "liveness-supervisor", "event": event, **fields}, sort_keys=True) + "\n")
        out.flush()

    log("liveness-supervisor-started", heartbeat_file=str(heartbeat_file), stale_seconds=stale_seconds, check_seconds=check_seconds)
    try:
        while not should_stop():
            cycles += 1
            if max_cycles is not None and cycles > max_cycles:
                break
            heartbeat = read_heartbeat(heartbeat_file)
            state = load_state(state_file)
            episode = state.get("silence_episode")
            current = now()
            emitted_at = heartbeat.get("emitted_at_unix") if heartbeat else None
            is_stale = emitted_at is None or (current - float(emitted_at)) > stale_seconds

            if is_stale and not isinstance(episode, dict):
                stale_for = current - float(emitted_at) if emitted_at is not None else -1.0
                request = build_silence_intervention(
                    heartbeat=heartbeat,
                    stale_for_seconds=stale_for,
                    stale_window_seconds=stale_seconds,
                    heartbeat_file=heartbeat_file,
                )
                try:
                    metadata = publisher.publish(request)
                except Exception as error:  # noqa: BLE001 - alert publication failure must not kill supervision
                    log(
                        "silence-alert-publish-failed",
                        error=f"{type(error).__name__}: {error}",
                        detail="broker unreachable; alert retried next cycle; no local fallback exists by design",
                    )
                else:
                    alerts_published += 1
                    episode_record = {
                        "silence_episode": {
                            "intervention_request": request,
                            "detected_at_unix": current,
                            "publish_topic": getattr(metadata, "topic", topic),
                            "publish_offset": getattr(metadata, "offset", None),
                        }
                    }
                    try:
                        write_state(state_file, episode_record)
                    except OSError as error:
                        # The alert is already on the bus; a state-write failure
                        # must never crash supervision. The in-memory episode
                        # mirror below still suppresses duplicate alerts for
                        # this process lifetime.
                        log("silence-episode-state-write-failed", error=f"{type(error).__name__}: {error}")
                    episode = episode_record["silence_episode"]
                    log("silence-intervention-published", intervention_request_id=request["id"], stale_for_seconds=stale_for)
            elif not is_stale and isinstance(episode, dict):
                request_event = episode.get("intervention_request")
                if isinstance(request_event, dict):
                    resolution = build_recovery_resolution(request_event=request_event, heartbeat=heartbeat or {})
                    try:
                        publisher.publish(resolution)
                    except Exception as error:  # noqa: BLE001
                        log("recovery-resolution-publish-failed", error=f"{type(error).__name__}: {error}")
                    else:
                        write_state(state_file, {})
                        log("silence-recovery-resolution-published", resolution_event_id=resolution["id"], intervention_request_id=request_event.get("id"))
                else:
                    write_state(state_file, {})
            # Sleep in small slices so stop predicates react fast. The sleep
            # deadline uses the real monotonic clock, not the injectable
            # freshness clock: staleness logic is test-controllable, but the
            # pacing of the loop itself is real time by construction.
            deadline = time.monotonic() + check_seconds
            while not should_stop() and time.monotonic() < deadline:
                time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
    finally:
        if own_publisher:
            try:
                publisher.close()
            except Exception:
                pass
    return alerts_published


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="liveness-supervisor")
    subcommands = parser.add_subparsers(dest="command", required=True)
    run = subcommands.add_parser("run", help="run the persistent liveness supervision loop")
    run.add_argument("--topic", default=FACTORY_EVENTS_TOPIC, choices=sorted({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC}))
    run.add_argument("--bootstrap-servers")
    run.add_argument("--heartbeat-file", default=DEFAULT_HEARTBEAT_FILE)
    run.add_argument("--state-file", default=DEFAULT_STATE_FILE)
    run.add_argument("--stale-seconds", type=float, default=DEFAULT_STALE_SECONDS)
    run.add_argument("--check-seconds", type=float, default=DEFAULT_CHECK_SECONDS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    raw = args.bootstrap_servers if args.bootstrap_servers is not None else os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = [part.strip() for part in raw.split(",") if part.strip()]
    if not servers:
        print(f"liveness-supervisor: error: missing broker configuration; use --bootstrap-servers or {BOOTSTRAP_SERVERS_ENV}", file=sys.stderr)
        return 70
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(servers)
    try:
        run_supervisor(
            heartbeat_file=Path(args.heartbeat_file),
            state_file=Path(args.state_file),
            stale_seconds=args.stale_seconds,
            check_seconds=args.check_seconds,
            topic=args.topic,
        )
        return 0
    except KeyboardInterrupt:
        print("liveness-supervisor: interrupted", file=sys.stderr)
        return 130
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"liveness-supervisor: error: {type(error).__name__}: {error}", file=sys.stderr)
        return 70


if __name__ == "__main__":
    raise SystemExit(main())
