"""Persistent dispatcher dedup/retry state.

The store is local infrastructure state, not a factory projection and not a
second bus. It is deliberately plain versioned JSON written atomically. The
dispatcher remains single-process; no multi-writer locking semantics are
claimed.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

DEFAULT_STORE_PATH = Path(".factory/dispatcher-state/dedup-store.json")


class DispatcherStoreError(RuntimeError):
    """Persistent dispatcher state is missing/invalid in a way that fails closed."""


def normalize_event_id(value: str) -> str:
    return str(uuid.UUID(value))


def same_uuid(left: str, right: str) -> bool:
    try:
        return uuid.UUID(left) == uuid.UUID(right)
    except (ValueError, TypeError, AttributeError):
        return False


class DispatcherStore:
    """Small persistent keyed store for idempotent per-trigger retry state."""

    def __init__(self, path: str | Path = DEFAULT_STORE_PATH):
        self.path = Path(path)
        self.records: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.records = {}
            return
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise DispatcherStoreError(
                f"dispatcher dedup store {self.path} is unreadable or corrupt: {error}"
            ) from error
        if not isinstance(document, dict) or document.get("version") != 1 or not isinstance(document.get("records"), dict):
            raise DispatcherStoreError(
                f"dispatcher dedup store {self.path} is corrupt: expected version 1 object with records"
            )
        for key, record in document["records"].items():
            if not isinstance(record, dict) or not isinstance(record.get("triggering_event"), dict):
                raise DispatcherStoreError(
                    f"dispatcher dedup store {self.path} is corrupt: record {key!r} lacks a triggering event"
                )
        self.records = dict(document["records"])

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"version": 1, "records": self.records},
            ensure_ascii=True,
            sort_keys=True,
            indent=2,
        ) + "\n"
        temporary = self.path.with_suffix(self.path.suffix + f".{os.getpid()}.tmp")
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, self.path)

    @staticmethod
    def key_for_event(event: dict[str, Any]) -> str:
        return normalize_event_id(str(event["id"]))

    def has_event(self, event: dict[str, Any]) -> bool:
        return self.key_for_event(event) in self.records

    def add_trigger(self, event: dict[str, Any], *, now: float | None = None) -> tuple[dict[str, Any], bool]:
        """Insert one trigger unless already present. Returns ``(record, created)``."""

        key = self.key_for_event(event)
        if key in self.records:
            return self.records[key], False
        record = {
            "event_id": event["id"],
            "status": "scheduled",
            "attempts": 0,
            "next_attempt_at": time.time() if now is None else now,
            "triggering_event": event,
            "intervention_request_id": None,
            "redispatch_count": 0,
            "last_failure": None,
            "created_at": time.time() if now is None else now,
            "updated_at": time.time() if now is None else now,
        }
        self.records[key] = record
        self.save()
        return record, True

    def add_correction_record(
        self,
        *,
        key_event_id: str,
        triggering_event: dict[str, Any],
        correction: dict[str, Any],
        now: float | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Insert one MP-15 correction-cycle dispatch record unless already present.

        The record is keyed by the rejecting audit event id (unique per audit,
        naturally idempotent). Its ``triggering_event`` is the original pitch
        event so actor selection stays purely type-based; the ``correction``
        object carries the findings, continuation branch, causation override,
        and cycle number.
        """

        key = normalize_event_id(str(key_event_id))
        if key in self.records:
            return self.records[key], False
        moment = time.time() if now is None else now
        record = {
            "event_id": str(key_event_id),
            "status": "scheduled",
            "attempts": 0,
            "next_attempt_at": moment,
            "triggering_event": triggering_event,
            "correction": correction,
            "intervention_request_id": None,
            "redispatch_count": 0,
            "last_failure": None,
            "created_at": moment,
            "updated_at": moment,
        }
        self.records[key] = record
        self.save()
        return record, True

    def update_record(self, event_id: str, **changes: Any) -> dict[str, Any]:
        key = normalize_event_id(event_id)
        if key not in self.records:
            raise DispatcherStoreError(f"cannot update absent dedup record for event {event_id}")
        self.records[key].update(changes)
        self.records[key]["updated_at"] = time.time()
        self.save()
        return self.records[key]

    def due_records(self, *, now: float | None = None) -> list[dict[str, Any]]:
        moment = time.time() if now is None else now
        return [
            record
            for record in self.records.values()
            if record.get("status") == "scheduled"
            and float(record.get("next_attempt_at", 0)) <= moment
        ]

    def find_escalation_for_resolution(self, resolution_event: dict[str, Any]) -> dict[str, Any] | None:
        causation = resolution_event.get("causationid")
        if not isinstance(causation, str):
            return None
        for record in self.records.values():
            request_id = record.get("intervention_request_id")
            if record.get("status") == "escalated" and isinstance(request_id, str) and same_uuid(causation, request_id):
                return record
        return None

    def clear_for_redispatch(
        self,
        record: dict[str, Any],
        *,
        now: float | None = None,
        consumed_resolution_id: str | None = None,
    ) -> dict[str, Any]:
        """Clear retry/dedup terminal state so the retained original trigger can dispatch again.

        ``consumed_resolution_id`` durably records which resolution fact armed
        this redispatch generation. Resolution subjects are shared across
        escalation generations by design, so restart reconciliation needs the
        consumption marker to distinguish a resolution already consumed by the
        live processing path from one that was never consumed because the
        dispatcher died first.
        """

        moment = time.time() if now is None else now
        return self.update_record(
            str(record["event_id"]),
            status="scheduled",
            attempts=0,
            next_attempt_at=moment,
            intervention_request_id=None,
            last_failure=None,
            redispatch_count=int(record.get("redispatch_count", 0)) + 1,
            consumed_resolution_id=consumed_resolution_id,
        )
