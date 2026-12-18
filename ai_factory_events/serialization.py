"""Deterministic serialization of factory events.

Serialization is part of the publish capability: publish transmits exactly
these bytes as the Kafka message value. The deterministic rules are part of
the documented SDK contract:

- object members are ordered lexicographically at every nesting level
  (``json.dumps`` ``sort_keys`` semantics, ordered by Unicode code point);
- separators are compact: no whitespace after ``,`` or ``:``;
- output is encoded as UTF-8 without ASCII escaping, so non-ASCII characters
  serialize as their canonical UTF-8 byte sequences;
- the same input document always produces exactly the same bytes.

Serialization is a pure function. It does not validate; the publish path
always validates before serializing.
"""

from __future__ import annotations

import json
from typing import Any


def serialize_event(event: dict[str, Any]) -> bytes:
    """Serialize an event document to its deterministic compact UTF-8 bytes.

    Non-standard JSON numeric values (NaN, Infinity, -Infinity) are not valid
    JSON and raise ``ValueError`` instead of producing a malformed document.
    """
    return json.dumps(
        event,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
