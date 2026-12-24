"""Raw ACP protocol-metadata capture boundary.

The factory transport rule (ADR-001) is deliberately simple: protocol-returned
metadata is preserved byte-for-byte as parsed JSON data, while content streams
never enter factory facts.  This module implements that boundary at the ACP
wire-observer layer.  It never parses values into normalized factory fields,
never renames protocol keys inside returned objects, and never synthesizes an
absent value.

The wire observer records JSON-RPC ``result`` objects for the session methods
the runtime invokes.  For ``session/update`` notifications it applies only the
metadata/content boundary required by the public-repository hygiene rule:
standardized content-stream update types are excluded whole; every other
update notification params object is copied verbatim.  Unknown future update
types are metadata by default and therefore flow forward without factory
changes.
"""

from __future__ import annotations

import copy
from typing import Any

# These ACP update types carry transcript/reasoning/tool/plan content rather
# than pure protocol metadata.  They are excluded whole.  This is a content
# boundary, not metadata field selection: no key inside an included object is
# removed or rewritten.
CONTENT_STREAM_SESSION_UPDATE_TYPES = frozenset(
    {
        "user_message_chunk",
        "agent_message_chunk",
        "agent_thought_chunk",
        "tool_call",
        "tool_call_update",
        "plan",
        "plan_update",
        "compaction_summary_chunk",
        "prompt_suggestions_update",
        "session_message",
        "session_message_chunk",
        "notice",
    }
)

SESSION_RESPONSE_METHODS = frozenset({"initialize", "session/new", "session/prompt"})


def session_update_type(update: Any) -> str | None:
    """Return the wire-level update discriminator without normalizing aliases."""

    if not isinstance(update, dict):
        return None
    value = update.get("sessionUpdate", update.get("session_update"))
    return value if isinstance(value, str) else None


def is_content_stream_update(update: Any) -> bool:
    """Whether one raw ACP session update is a content-stream object."""

    return session_update_type(update) in CONTENT_STREAM_SESSION_UPDATE_TYPES


class RawAcpSessionMetadataCapture:
    """Capture raw session protocol metadata observed on the ACP wire.

    The class performs no validation and no schema interpretation.  JSON-RPC
    correlation is only transport bookkeeping needed to associate a result
    object with the method that produced it.  Every stored value is a deep
    copy of the complete wire object subtree exactly as decoded from the
    agent's response or notification.
    """

    def __init__(self) -> None:
        self._pending_methods: dict[Any, str] = {}
        self._responses: dict[str, dict[str, Any]] = {}
        self._metadata_updates: list[dict[str, Any]] = []

    def observe(self, direction: str, message: Any) -> None:
        """Observe one raw JSON-RPC message in either direction."""

        if not isinstance(message, dict):
            return
        if direction == "outgoing":
            method = message.get("method")
            request_id = message.get("id")
            if isinstance(method, str) and method in SESSION_RESPONSE_METHODS and request_id is not None:
                self._pending_methods[request_id] = method
            return

        request_id = message.get("id")
        if request_id in self._pending_methods and isinstance(message.get("result"), dict):
            method = self._pending_methods[request_id]
            self._responses[method] = copy.deepcopy(message["result"])
            return

        if message.get("method") == "session/update":
            params = message.get("params")
            if not isinstance(params, dict):
                return
            update = params.get("update")
            if is_content_stream_update(update):
                return
            self._metadata_updates.append(copy.deepcopy(params))

    def metadata(self) -> dict[str, Any] | None:
        """Return the captured metadata container, or None when nothing exists.

        Keys are exact ACP method names.  Their values/lists contain complete
        raw protocol objects.  Absent methods or absent fields inside those
        objects remain absent.
        """

        metadata: dict[str, Any] = {}
        for method in ("initialize", "session/new", "session/prompt"):
            if method in self._responses:
                metadata[method] = copy.deepcopy(self._responses[method])
        if self._metadata_updates:
            metadata["session/update"] = copy.deepcopy(self._metadata_updates)
        return metadata or None
