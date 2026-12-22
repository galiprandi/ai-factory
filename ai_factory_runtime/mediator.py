"""MP-14 host-side mediation service for the builder's exactly-one MCP tool.

The in-container component is a dumb pipe (an MCP stdio server that HTTP
POSTs tool invocations to this service). All validation and publishing live
here, host-side: payloads are validated against the existing
``human_intervention.requested.v1`` contract and published through the
validated SDK path. The agent container never talks to the bus.

The service is deliberately tiny: one endpoint, one per job, bound to an
ephemeral port, started before the container launches and stopped when the
job ends.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ai_factory_events import EventPublisher, construct_event

INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
MEDIATOR_SOURCE = "urn:ai-factory:producer:builder-mediator"


class HelpRequestMediator:
    """Per-job host-side mediation of ``request_human_help`` invocations."""

    def __init__(
        self,
        *,
        publisher: EventPublisher,
        triggering_event: dict[str, Any],
        actor_urn: str,
    ) -> None:
        self._publisher = publisher
        self._triggering_event = triggering_event
        self._actor_urn = actor_urn
        self.requests: list[dict[str, Any]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def _validate_payload(self, payload: Any) -> tuple[bool, str]:
        if not isinstance(payload, dict):
            return False, "payload is not an object"
        allowed = {"summary", "context"}
        unknown = sorted(set(payload) - allowed)
        if unknown:
            return False, f"payload carries unknown fields: {', '.join(unknown)}"
        for key in ("summary", "context"):
            value = payload.get(key)
            if not isinstance(value, str) or not value.strip():
                return False, f"payload field {key!r} must be a non-empty string"
        return True, ""

    def _publish_help_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        # The tool is exactly-once per job/chain even if the agent invokes it
        # repeatedly while waiting. Repeated invocations receive the original
        # bus fact id rather than manufacturing intervention spam.
        if self.requests:
            return self.requests[0]
        event = construct_event(
            type=INTERVENTION_REQUESTED,
            source=MEDIATOR_SOURCE,
            actor=self._actor_urn,
            caused_by=self._triggering_event,
            subject=f"builder-help/{self._triggering_event['id']}",
            data={
                "summary": payload["summary"].strip(),
                "context": payload["context"].strip(),
                "options": [
                    "provide guidance and approve re-dispatch of the original triggering event",
                    "abandon this work item",
                ],
            },
        )
        metadata = self._publisher.publish(event)
        record = {
            "event_id": event["id"],
            "topic": metadata.topic,
            "partition": metadata.partition,
            "offset": metadata.offset,
            "summary": payload["summary"].strip(),
        }
        self.requests.append(record)
        return record

    def _handler_class(self) -> type[BaseHTTPRequestHandler]:
        mediator = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 — stdlib handler API
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                raw = self.rfile.read(max(length, 0))
                try:
                    payload = json.loads(raw.decode("utf-8")) if raw else {}
                except Exception:
                    self._respond(400, {"error": "request body is not valid JSON"})
                    return
                valid, reason = mediator._validate_payload(payload)
                if not valid:
                    self._respond(422, {"error": reason})
                    return
                try:
                    record = mediator._publish_help_request(payload)
                except Exception as error:
                    self._respond(500, {"error": f"publication failed: {type(error).__name__}"})
                    return
                self._respond(
                    200,
                    {
                        "recorded": True,
                        "event_id": record["event_id"],
                        "message": (
                            "Your help request was recorded and published to the factory bus. "
                            "A human operator will act on it. Finish your turn now."
                        ),
                    },
                )

            def _respond(self, status: int, body: dict[str, Any]) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args: Any) -> None:
                pass

        return Handler

    def start(self) -> int:
        """Start the service on an ephemeral port. Returns the bound port."""

        if self._server is not None:
            raise RuntimeError("mediator already started")
        self._server = ThreadingHTTPServer(("0.0.0.0", 0), self._handler_class())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return int(self._server.server_address[1])

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
            self._thread = None
