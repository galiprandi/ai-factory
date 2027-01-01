"""Dispatcher liveness heartbeat: emission primitives.

MP-31: factory silence must be mechanically detectable. The dispatcher emits
a periodic heartbeat through two deliberately independent paths:

- a contract-valid ``ai_factory.liveness.heartbeat.v1`` event on the bus
  (replay-derived truth), and
- a local JSON state file written atomically, which survives bus-independent
  failure modes (broker death, network partition) that the bus path cannot.

Both emissions are best-effort by design: a heartbeat publication failure
must never kill the dispatcher, because the heartbeat's entire purpose is to
observe dispatcher liveness — including degraded states — rather than to
gate work. The local-file path is the supervision source of truth precisely
because it does not depend on the infrastructure whose failure it must
detect.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ai_factory_events import construct_event

HEARTBEAT_EVENT_TYPE = "ai_factory.liveness.heartbeat.v1"
HEARTBEAT_COMPONENT = "actor-dispatcher"
HEARTBEAT_SOURCE = "urn:ai-factory:producer:actor-dispatcher"
HEARTBEAT_ACTOR = "urn:ai-factory:actor:dispatcher"
HEARTBEAT_SUBJECT = "liveness/actor-dispatcher"

#: Default heartbeat cadence. Bounded in seconds, not hours: an operator
#: staleness window of a few minutes detects factory death fast enough for
#: human response while remaining cheap on the bus.
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30.0

#: Default local heartbeat state file, next to the other dispatcher state.
DEFAULT_HEARTBEAT_PATH = Path(".factory/dispatcher-state/heartbeat.json")


class HeartbeatEmitter:
    """Emit dual-path liveness heartbeats for one dispatcher process.

    The emitter owns no thread of its own; the dispatcher calls ``maybe_emit``
    from its main loop. During long-running jobs the same method is invoked
    through the runtime progress callback that fires on every ACP session
    update, so heartbeat emission continues while the factory is busy — the
    wedge case is "no progress", and a busy-but-progressing factory must
    heartbeat normally exactly as a healthy idle one does.
    """

    def __init__(
        self,
        *,
        file_path: Path,
        interval_seconds: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        publisher: Any = None,
        topic: str | None = None,
        now: Any = time.time,
        output: Any = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("heartbeat interval must be positive")
        self.file_path = Path(file_path)
        self.interval_seconds = float(interval_seconds)
        self.publisher = publisher
        self.topic = topic
        self._now = now
        self._output = output
        self._last_emit_at: float | None = None
        self._window_completed = 0
        self._active_job_id: str | None = None
        self._active_job_started_at: float | None = None
        self._last_consumed_offset: int | None = None
        self._last_consumed_at: float | None = None
        self._probe_hold: dict[str, Any] | None = None

    # -- state feeding -------------------------------------------------

    def note_job_started(self, job_id: str) -> None:
        self._active_job_id = str(job_id)
        self._active_job_started_at = self._now()

    def note_job_finished(self) -> None:
        self._active_job_id = None
        self._active_job_started_at = None
        self._window_completed += 1

    def note_probe_hold(self, triggering_event_id: str, *, failures: int, next_probe_at: float) -> None:
        """Record one model-probe hold so heartbeat payloads expose it.

        A probe-held job never launches a container, so it never surfaces
        through the busy/active-job fields; without this note a factory
        waiting on an incapacitated provider would look healthily idle in
        exactly the degraded window supervision must observe.
        """

        self._probe_hold = {
            "triggering_event_id": str(triggering_event_id),
            "model_probe_failures": int(failures),
            "next_probe_at_unix": float(next_probe_at),
        }

    def clear_probe_hold(self) -> None:
        self._probe_hold = None

    @property
    def active_job_id(self) -> str | None:
        """The currently running job id, or None when the dispatcher is idle."""
        return self._active_job_id

    def note_consumed(self, *, offset: int | None) -> None:
        if offset is not None:
            self._last_consumed_offset = int(offset)
        self._last_consumed_at = self._now()

    # -- emission ------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """Current liveness payload, identical shape for both emission paths."""
        return {
            "component": HEARTBEAT_COMPONENT,
            "emitted_at_unix": float(self._now()),
            "status": "busy" if self._active_job_id is not None else "idle",
            "active_job_id": self._active_job_id,
            "active_job_started_at_unix": self._active_job_started_at,
            "last_consumed_offset": self._last_consumed_offset,
            "last_consumed_at_unix": self._last_consumed_at,
            "jobs_completed_in_window": self._window_completed,
            "probe_hold": self._probe_hold,
        }

    def due(self) -> bool:
        if self._last_emit_at is None:
            return True
        return (self._now() - self._last_emit_at) >= self.interval_seconds

    def maybe_emit(self, *, force: bool = False) -> bool:
        """Emit one heartbeat through both paths when the cadence is due.

        Returns True when an emission happened. Failures on either path are
        logged and swallowed: heartbeat emission must never kill the process
        it supervises.
        """
        if not force and not self.due():
            return False
        payload = self.snapshot()
        self._last_emit_at = self._now()
        self._window_completed = 0
        self._write_file(payload)
        self._publish_bus(payload)
        return True

    def _write_file(self, payload: dict[str, Any]) -> None:
        try:
            from ai_factory_runtime.runtime import write_json_atomic

            write_json_atomic(self.file_path, payload)
        except Exception as error:  # noqa: BLE001 - best-effort by design
            self._log("heartbeat-file-write-failed", error=f"{type(error).__name__}: {error}")

    def _publish_bus(self, payload: dict[str, Any]) -> None:
        if self.publisher is None:
            return
        try:
            event = construct_event(
                type=HEARTBEAT_EVENT_TYPE,
                source=HEARTBEAT_SOURCE,
                actor=HEARTBEAT_ACTOR,
                subject=HEARTBEAT_SUBJECT,
                data=dict(payload),
            )
            self.publisher.publish(event)
            self._log("heartbeat-published", event_id=event["id"])
        except Exception as error:  # noqa: BLE001 - best-effort by design
            self._log("heartbeat-bus-publish-failed", error=f"{type(error).__name__}: {error}")

    def _log(self, event: str, **fields: Any) -> None:
        if self._output is None:
            return
        try:
            import json

            record = {"time_unix": self._now(), "component": "actor-dispatcher", "event": event, **fields}
            self._output.write(json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n")
            self._output.flush()
        except Exception:
            pass
