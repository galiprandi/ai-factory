"""Shared cancellation projection derived from bus facts.

Both the dispatcher and the reactor derive cancellation truth independently
from the event log: an operator-published ``work_cancellation.requested``
fact is authoritative at defined machinery boundaries. The projection is a
pure fold — deterministic, replay-derived, and free of local mutable truth.

Semantics:

- a cancellation cancels exactly one work identifier: an intake submission
  event id, a chain correlation root id, or a reactor registration event id;
- cancellation facts are idempotent: duplicates cancel nothing further;
- cancellation is irreversible: no event type can negate it, and this module
  recognizes no inverse.

UUID comparison is semantic (canonical form), aligned with the rest of the
factory's identity handling.
"""

from __future__ import annotations

import uuid
from typing import Any, Iterable

CANCELLATION_REQUESTED_TYPE = "ai_factory.work_cancellation.requested.v1"
CANCELLATION_APPLIED_TYPE = "ai_factory.work_cancellation.applied.v1"

# Cancellation facts are operator-only: the accountable actor URN must use
# the ``operator`` identity prefix. Machine actors (dispatcher, reactor,
# fixture agents) can never validly request cancellation.
OPERATOR_ACTOR_PREFIX = "urn:ai-factory:actor:operator"


def canonical_uuid(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


def is_operator_cancellation(event: dict[str, Any]) -> bool:
    """True when the event is a validly-attributed operator cancellation request."""

    if not isinstance(event, dict) or event.get("type") != CANCELLATION_REQUESTED_TYPE:
        return False
    actor = event.get("actor")
    if not isinstance(actor, str) or not actor.startswith(OPERATOR_ACTOR_PREFIX):
        return False
    data = event.get("data")
    return isinstance(data, dict) and canonical_uuid(data.get("work_id")) is not None


def collect_cancellations(documents: Iterable[Any]) -> dict[str, dict[str, Any]]:
    """Fold ordered bus documents into ``{canonical work_id: first cancellation event}``.

    Only operator-attributed cancellation facts count. The earliest fact in
    bus order is the authoritative one; duplicates are inert by construction.
    Non-dict items and documents without a usable work_id are ignored.
    """

    cancelled: dict[str, dict[str, Any]] = {}
    for item in documents:
        document = getattr(item, "document", item)
        if not isinstance(document, dict):
            continue
        if not is_operator_cancellation(document):
            continue
        work_id = canonical_uuid(document["data"]["work_id"])
        if work_id is not None and work_id not in cancelled:
            cancelled[work_id] = document
    return cancelled


def cancellation_targets_for_event(event: dict[str, Any]) -> set[str]:
    """Canonical work identifiers a triggering event is answerable to.

    A chain event is cancellable through its correlation root id or through
    its own event id (the intake submission or registration id that starts
    the chain IS the correlation root for root events, but caused events
    carry it as a separate attribute).
    """

    targets: set[str] = set()
    if not isinstance(event, dict):
        return targets
    for key in ("id", "correlationid"):
        canonical = canonical_uuid(event.get(key))
        if canonical is not None:
            targets.add(canonical)
    return targets


def cancellation_for_event(
    event: dict[str, Any], cancelled: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    """The operator cancellation covering this event's chain, or None."""

    for target in sorted(cancellation_targets_for_event(event)):
        if target in cancelled:
            return cancelled[target]
    return None
