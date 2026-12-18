"""Construction of AI factory events.

Construction builds the event envelope with correct mechanics by default:
``id`` (UUID), ``time`` (canonical UTC ``Z`` form), and ``specversion``
(``"1.0"``) are generated unless explicitly overridden, ``datacontenttype``
is fixed to ``"application/json"``, and ``dataschema`` is derived exactly
from the event type. Correlation semantics are always derived:

- a root event (no ``caused_by``) uses its own ``id`` as ``correlationid``
  and carries no ``causationid``;
- a caused event derives ``correlationid`` from the causing event's
  ``correlationid`` and sets ``causationid`` to the causing event's ``id``.

Construction is not validation: it produces correct envelopes for correct
inputs, while ``validate_event`` and the publish path enforce the full
contract. Inputs that make mechanical envelope construction impossible
(an event type from which no dataschema can be derived, a causing event
without usable identifiers, extension names colliding with managed envelope
attributes) are programming errors and raise ``ValueError``.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

# Mirror of the contract event-type syntax, required for mechanical
# dataschema derivation during construction. Validation re-checks the type
# against the pattern compiled from the contract schema itself.
_EVENT_TYPE_RE = re.compile(
    r"^ai_factory\.[a-z][a-z0-9_-]*\.[a-z][a-z0-9_-]*\.v[1-9][0-9]*$"
)

#: Envelope attributes managed by construction plus the always-forbidden
#: binary-payload member. Extension attributes must not collide with them.
MANAGED_ENVELOPE_ATTRIBUTES = frozenset(
    {
        "specversion",
        "id",
        "source",
        "type",
        "time",
        "datacontenttype",
        "dataschema",
        "actor",
        "correlationid",
        "causationid",
        "subject",
        "data",
        "data_base64",
    }
)

SPECVERSION = "1.0"
DATA_CONTENT_TYPE = "application/json"


def format_canonical_utc(moment: datetime) -> str:
    """Format a timezone-aware datetime in the canonical factory UTC form.

    The canonical form uses uppercase ``T`` as the date/time separator and
    uppercase ``Z`` as the UTC suffix, with fractional seconds only when the
    moment carries nonzero microseconds.
    """
    if moment.tzinfo is None:
        raise ValueError(
            "cannot format a naive datetime in canonical UTC form; use a timezone-aware datetime"
        )
    utc_moment = moment.astimezone(timezone.utc)
    rendered = utc_moment.strftime("%Y-%m-%dT%H:%M:%S")
    if utc_moment.microsecond:
        rendered += f".{utc_moment.microsecond:06d}"
    return rendered + "Z"


def canonical_utc_now() -> str:
    """Current time in the canonical factory UTC form."""
    return format_canonical_utc(datetime.now(timezone.utc))


def _coerce_time_override(time_override: str | datetime) -> str:
    if isinstance(time_override, datetime):
        return format_canonical_utc(time_override)
    if isinstance(time_override, str):
        return time_override
    raise ValueError(
        f"time override must be a canonical UTC timestamp string or a timezone-aware datetime, got {type(time_override).__name__}"
    )


def derive_dataschema_for_type(event_type: str) -> str:
    """Derive the exact dataschema URN for an event type during construction.

    Raises ``ValueError`` when the type does not have the factory event type
    syntax, because no dataschema can be mechanically derived from it.
    """
    if not isinstance(event_type, str) or _EVENT_TYPE_RE.fullmatch(event_type) is None:
        raise ValueError(
            f"cannot construct an event for type {event_type!r}: the type must match "
            "ai_factory.<domain>.<fact>.v<major> so its dataschema can be derived exactly"
        )
    semantic_and_version = event_type.removeprefix("ai_factory.")
    domain, fact, version = semantic_and_version.split(".")
    return f"urn:ai-factory:schema:{domain}.{fact}.{version}"


def construct_event(
    *,
    type: str,
    source: str,
    actor: str,
    data: dict[str, Any],
    subject: str | None = None,
    extensions: dict[str, Any] | None = None,
    caused_by: dict[str, Any] | None = None,
    id: str | None = None,
    time: str | datetime | None = None,
    specversion: str = SPECVERSION,
) -> dict[str, Any]:
    """Construct a factory event envelope as a plain JSON-compatible dict.

    Parameters:

    - ``type``: factory event type ``ai_factory.<domain>.<fact>.v<major>``;
      ``dataschema`` is derived exactly from it.
    - ``source``: technical producer identity URN.
    - ``actor``: accountable semantic actor identity URN.
    - ``data``: payload JSON object (required, may be empty).
    - ``subject``: optional CloudEvents subject.
    - ``extensions``: optional CloudEvents extension attributes. Names must
      not collide with managed envelope attributes.
    - ``caused_by``: optional causing event. When present, ``correlationid``
      is derived from the causing event's ``correlationid`` and
      ``causationid`` is set to the causing event's ``id``. When absent, the
      event is a root event: ``correlationid`` equals its own ``id``.
    - ``id``, ``time``, ``specversion``: optional explicit overrides for the
      generated defaults, primarily for deterministic tests and evidence.
      ``time`` accepts a canonical UTC timestamp string or a timezone-aware
      datetime.

    The result is a plain dict. Construction does not validate the event
    against the contract; use ``validate_event`` for explicit validation or
    rely on the publish path, which always validates first.
    """
    event_id = id if id is not None else str(uuid.uuid4())
    event_time = (
        canonical_utc_now() if time is None else _coerce_time_override(time)
    )

    if caused_by is None:
        correlationid = event_id
        causationid = None
    else:
        if not isinstance(caused_by, dict):
            raise ValueError("caused_by must be the causing event as a dict")
        causing_correlationid = caused_by.get("correlationid")
        causing_id = caused_by.get("id")
        if not isinstance(causing_correlationid, str) or not isinstance(causing_id, str):
            raise ValueError(
                "caused_by event must carry string correlationid and id attributes so correlation can be derived"
            )
        correlationid = causing_correlationid
        causationid = causing_id

    if extensions:
        collisions = sorted(
            name for name in extensions if name in MANAGED_ENVELOPE_ATTRIBUTES
        )
        if collisions:
            raise ValueError(
                "extension attributes must not collide with managed envelope attributes: "
                + ", ".join(collisions)
            )

    event: dict[str, Any] = {
        "specversion": specversion,
        "id": event_id,
        "source": source,
        "type": type,
        "time": event_time,
        "datacontenttype": DATA_CONTENT_TYPE,
        "dataschema": derive_dataschema_for_type(type),
        "actor": actor,
        "correlationid": correlationid,
    }
    if causationid is not None:
        event["causationid"] = causationid
    if subject is not None:
        event["subject"] = subject
    if extensions:
        for name, value in extensions.items():
            event[name] = value
    event["data"] = data
    return event
