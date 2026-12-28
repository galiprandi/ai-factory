#!/usr/bin/env python3
"""MP-28 real-broker isolated-topic harness for the deterministic Reactor.

This harness proves the dependency lifecycle against the real broker using
ONLY the isolated smoke topic ``ai-factory.smoke.v1``. It never publishes to
the operational topic and never triggers production construction: no valid
``pitch.approved`` chain is started by real intake semantics because the
harness fabricates terminal merge chains locally inside the smoke topic, and
no dispatcher is required or started by this harness.

Demonstrated evidence:

1. dependency ``B -> A`` registered and held;
2. no intake submission for ``B`` before ``A``'s terminal merge fact;
3. after the terminal merge fact, exactly one release and exactly one intake
   submission for ``B``;
4. a second registration depending on already merged work releases without
   waiting;
5. invalid dependency registration is visibly rejected;
6. service restart/replay does not duplicate the intake submission.

The harness publishes real factory facts through the real SDK publisher and
runs real Reactor service instances against the real broker. It writes a JSON
evidence artifact to ``.factory/evidence/mp28/``.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import Contract, EventPublisher, construct_event, replay_events  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV, SMOKE_TOPIC  # noqa: E402
from ai_factory_runtime.reactor import (  # noqa: E402
    INTAKE_SUBMITTED,
    REACTOR_REGISTRATION_ACCEPTED,
    REACTOR_REGISTRATION_REJECTED,
    REACTOR_WORK_REGISTERED,
    REACTOR_WORK_RELEASED,
    MERGE_COMPLETED_V2,
    Reactor,
    ReactorConfig,
    operator_projection_rows,
)

HARNESS_SOURCE = "urn:ai-factory:producer:mp28-reactor-harness"
HARNESS_ACTOR = "urn:ai-factory:actor:machine.mp28-harness"
EVIDENCE_DIR = Path(".factory/evidence/mp28")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def publish(publisher: EventPublisher, event: dict[str, Any]) -> dict[str, Any]:
    delivery = publisher.publish(event)
    return {
        **event,
        "_delivery": {"topic": delivery.topic, "partition": delivery.partition, "offset": delivery.offset},
    }


def bus_documents(bootstrap_servers: list[str], topic: str, timeout: float = 8.0) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for message in replay_events(topic, bootstrap_servers=bootstrap_servers, timeout_seconds=timeout):
        document = getattr(message, "document", None)
        if isinstance(document, dict):
            documents.append(document)
    return documents


def fabricate_terminal_merge(publisher: EventPublisher, registration: dict[str, Any]) -> dict[str, Any]:
    """Fabricate the full causal chain ending in terminal merge for a registration.

    This simulates what the downstream factory chain WOULD produce, entirely
    inside the isolated smoke topic. The harness never starts a dispatcher and
    the smoke topic is not the operational intake path, so no production
    construction can be triggered.
    """

    release = publish(
        publisher,
        construct_event(
            type=REACTOR_WORK_RELEASED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            caused_by=registration,
            data={
                "registration_id": registration["id"],
                "dependency_work_ids": [],
                "dependency_semantics": "all_of_terminal_merge",
                "satisfying_trigger_event_ids": [],
            },
        ),
    )
    intake = publish(
        publisher,
        construct_event(
            type=INTAKE_SUBMITTED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            caused_by=release,
            data={
                "title": registration["data"]["title"],
                "work_text": registration["data"]["work_text"],
                "target_repository": registration["data"]["target_repository"],
                "base_branch": registration["data"]["base_branch"],
            },
        ),
    )
    pitch = publish(
        publisher,
        construct_event(
            type="ai_factory.pitch.approved.v1",
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            caused_by=intake,
            data={"title": registration["data"]["title"], "pitch_text": "harness-fabricated pitch"},
        ),
    )
    impl = publish(
        publisher,
        construct_event(
            type="ai_factory.implementation.completed.v2",
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            caused_by=pitch,
            data={
                "outcome": "completed",
                "summary": "harness-fabricated implementation",
                "repository": registration["data"]["target_repository"],
            },
        ),
    )
    audit = publish(
        publisher,
        construct_event(
            type="ai_factory.audit.completed.v2",
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            caused_by=impl,
            data={"verdict": "pass", "findings": "harness-fabricated audit pass"},
        ),
    )
    return publish(
        publisher,
        construct_event(
            type=MERGE_COMPLETED_V2,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            caused_by=audit,
            data={
                "repository": registration["data"]["target_repository"],
                "summary": "harness-fabricated terminal merge",
            },
        ),
    )


def register_work(
    publisher: EventPublisher,
    title: str,
    dependencies: list[str],
) -> dict[str, Any]:
    return publish(
        publisher,
        construct_event(
            type=REACTOR_WORK_REGISTERED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "title": title,
                "work_text": f"MP-28 harness work: {title}",
                "target_repository": "example/mp28-harness",
                "base_branch": "main",
                "dependencies": dependencies,
            },
        ),
    )


class ReactorThread:
    """Run a real Reactor service instance in a thread against the real broker."""

    def __init__(self, bootstrap_servers: tuple[str, ...], topic: str, group_suffix: str):
        self.config = ReactorConfig(
            topic=topic,
            bootstrap_servers=bootstrap_servers,
            group_id=f"ai-factory-reactor-mp28-{group_suffix}",
            poll_seconds=0.2,
        )
        self.reactor = Reactor(self.config)
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.reactor.run_forever()
        except BaseException as error:  # noqa: BLE001 - recorded for harness evidence
            self.error = error

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.reactor.close()
        self.thread.join(timeout=10)


def wait_for(predicate, timeout_seconds: float, description: str) -> Any:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.5)
    raise TimeoutError(f"timed out waiting for {description}")


def count_type(documents: list[dict[str, Any]], event_type: str, **payload_match) -> list[dict[str, Any]]:
    matched = []
    for document in documents:
        if document.get("type") != event_type:
            continue
        data = document.get("data", {})
        if all(data.get(key) == value for key, value in payload_match.items()):
            matched.append(document)
    return matched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mp28-reactor-harness")
    parser.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    parser.add_argument("--timeout-seconds", type=float, default=90.0)
    args = parser.parse_args(argv)

    bootstrap_raw = os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = [part.strip() for part in bootstrap_raw.split(",") if part.strip()]
    if not servers:
        print(f"harness: missing {BOOTSTRAP_SERVERS_ENV}", file=sys.stderr)
        return 2

    topic = SMOKE_TOPIC
    evidence: dict[str, Any] = {
        "harness": "mp28-reactor",
        "started_at": utc_stamp(),
        "topic": topic,
        "isolation": (
            "isolated smoke topic only; no operational-topic publication; no dispatcher started; "
            "terminal merge chains fabricated inside the smoke topic so production construction "
            "can never be triggered"
        ),
        "bootstrap_servers": servers,
        "steps": [],
    }

    def step(name: str, **fields: Any) -> None:
        evidence["steps"].append({"step": name, **fields})
        print(f"harness: {name}: {json.dumps(fields, sort_keys=True)[:200]}", flush=True)

    run_label = uuid.uuid4().hex[:8]
    evidence["run_label"] = run_label
    publisher = EventPublisher(topic=topic)
    reactor1 = ReactorThread(tuple(servers), topic, "first")
    reactor1.start()
    time.sleep(2.0)
    if reactor1.error is not None:
        print(f"harness: reactor failed at startup: {reactor1.error}", file=sys.stderr)
        return 1
    step("reactor-started", instance="first")

    try:
        # --- Step 1: register A (zero deps) and B depending on A. -------------
        reg_a = register_work(publisher, f"mp28-A-{run_label}", [])
        reg_b = register_work(publisher, f"mp28-B-{run_label}", [reg_a["id"]])
        step("registered", a=reg_a["id"], b=reg_b["id"])

        # Wait until the reactor processed both registrations.
        def b_accepted() -> bool:
            docs = bus_documents(servers, topic)
            return any(
                d.get("type") == REACTOR_REGISTRATION_ACCEPTED
                and d.get("data", {}).get("registration_id") == reg_b["id"]
                for d in docs
            )

        wait_for(b_accepted, args.timeout_seconds, "acceptance of B")
        step("b-accepted")

        # --- Step 2: B must be held — no intake submission for B yet. ---------
        docs = bus_documents(servers, topic)
        intakes_b = [
            d for d in docs
            if d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-B-{run_label}"
            and d.get("source") == "urn:ai-factory:producer:reactor"
        ]
        step(
            "b-held-before-merge",
            intake_submissions_for_b=len(intakes_b),
            held=len(intakes_b) == 0,
        )
        if intakes_b:
            raise AssertionError("B entered intake before its dependency merge — pitch violation")

        # --- Step 3: fabricate A's terminal merge; expect exactly one release +
        # exactly one intake for B. -------------------------------------------
        merge_a = fabricate_terminal_merge(publisher, reg_a)
        step("a-merge-fabricated", merge_event_id=merge_a["id"])

        def b_released() -> list[dict[str, Any]] | bool:
            docs = bus_documents(servers, topic)
            intakes = [
                d for d in docs
                if d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-B-{run_label}"
                and d.get("source") == "urn:ai-factory:producer:reactor"
            ]
            return intakes if intakes else False

        intakes_b = wait_for(b_released, args.timeout_seconds, "release of B after merge")
        docs = bus_documents(servers, topic)
        releases_b = count_type(docs, REACTOR_WORK_RELEASED, registration_id=reg_b["id"])
        # The release published by the reactor (not harness-fabricated ones).
        reactor_releases_b = [r for r in releases_b if r.get("source") == "urn:ai-factory:producer:reactor"]
        reactor_intakes_b = [
            d for d in docs
            if d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-B-{run_label}"
            and d.get("source") == "urn:ai-factory:producer:reactor"
        ]
        step(
            "b-released-after-merge",
            reactor_release_count=len(reactor_releases_b),
            reactor_intake_count=len(reactor_intakes_b),
        )
        if len(reactor_releases_b) != 1 or len(reactor_intakes_b) != 1:
            raise AssertionError(
                f"expected exactly one release and one intake for B, got {len(reactor_releases_b)}/{len(reactor_intakes_b)}"
            )
        release_b = reactor_releases_b[0]
        intake_b = reactor_intakes_b[0]
        if intake_b["correlationid"] != reg_b["id"]:
            raise AssertionError("released intake correlation is not rooted in B's registration")
        if merge_a["id"] not in release_b["data"]["satisfying_trigger_event_ids"]:
            raise AssertionError("release payload does not carry the satisfying merge trigger event id")
        step(
            "b-correlation-verified",
            correlationid=intake_b["correlationid"],
            causationid=intake_b["causationid"],
            satisfying_triggers=release_b["data"]["satisfying_trigger_event_ids"],
        )

        # --- Step 4: registration depending on already-merged work releases ---
        reg_c = register_work(publisher, f"mp28-C-{run_label}", [reg_a["id"]])

        def c_released() -> bool:
            docs = bus_documents(servers, topic)
            return any(
                d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-C-{run_label}"
                and d.get("source") == "urn:ai-factory:producer:reactor"
                for d in docs
            )

        wait_for(c_released, args.timeout_seconds, "immediate release of C (born satisfied)")
        step("c-born-satisfied-released")

        # --- Step 5: invalid registration visibly rejected. -------------------
        unknown_id = str(uuid.uuid4())
        reg_bad = register_work(publisher, f"mp28-BAD-{run_label}", [unknown_id])

        def bad_rejected() -> bool:
            docs = bus_documents(servers, topic)
            return any(
                d.get("type") == REACTOR_REGISTRATION_REJECTED
                and d.get("data", {}).get("registration_id") == reg_bad["id"]
                for d in docs
            )

        wait_for(bad_rejected, args.timeout_seconds, "rejection of invalid registration")
        docs = bus_documents(servers, topic)
        rejection = next(
            d for d in docs
            if d.get("type") == REACTOR_REGISTRATION_REJECTED
            and d.get("data", {}).get("registration_id") == reg_bad["id"]
        )
        step(
            "bad-registration-rejected",
            rejection_reason=rejection["data"]["rejection_reason"],
        )
        if rejection["data"]["rejection_reason"] != "unknown-dependency":
            raise AssertionError("unexpected rejection reason for unknown dependency")

        # --- Step 6: restart the reactor; replay must not duplicate. ----------
        reactor1.stop()
        step("reactor-stopped", instance="first")
        before = bus_documents(servers, topic)
        intakes_b_before = len([
            d for d in before
            if d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-B-{run_label}"
            and d.get("source") == "urn:ai-factory:producer:reactor"
        ])

        reactor2 = ReactorThread(tuple(servers), topic, "second")
        reactor2.start()
        time.sleep(5.0)  # allow full replay + reconciliation pass
        # Feed a fresh empty registration to force evaluation cycles, then check.
        reg_d = register_work(publisher, f"mp28-D-{run_label}", [])

        def d_released() -> bool:
            docs = bus_documents(servers, topic)
            return any(
                d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-D-{run_label}"
                and d.get("source") == "urn:ai-factory:producer:reactor"
                for d in docs
            )

        wait_for(d_released, args.timeout_seconds, "release of D by restarted reactor")
        after = bus_documents(servers, topic)
        intakes_b_after = len([
            d for d in after
            if d.get("type") == INTAKE_SUBMITTED and d.get("data", {}).get("title") == f"mp28-B-{run_label}"
            and d.get("source") == "urn:ai-factory:producer:reactor"
        ])
        releases_b_after = len([
            d for d in after
            if d.get("type") == REACTOR_WORK_RELEASED and d.get("data", {}).get("registration_id") == reg_b["id"]
            and d.get("source") == "urn:ai-factory:producer:reactor"
        ])
        step(
            "restart-idempotence",
            intakes_b_before_restart=intakes_b_before,
            intakes_b_after_restart=intakes_b_after,
            releases_b_after_restart=releases_b_after,
            duplicated=intakes_b_after != 1 or releases_b_after != 1,
        )
        reactor2.stop()
        if intakes_b_after != 1 or releases_b_after != 1:
            raise AssertionError("restart/replay duplicated release or intake publication")

        # --- Operator visibility projection. ----------------------------------
        rows = operator_projection_rows(after)
        evidence["projection_rows"] = [
            row for row in rows if str(row.get("title", "")).endswith(run_label)
        ]
        evidence["status"] = "pass"
        step("harness-pass")

    except BaseException as error:  # noqa: BLE001 - harness evidence records failure honestly
        evidence["status"] = "fail"
        evidence["failure"] = f"{type(error).__name__}: {error}"
        print(f"harness: FAIL: {type(error).__name__}: {error}", file=sys.stderr)
    finally:
        try:
            reactor1.stop()
        except Exception:
            pass
        publisher.close()

    evidence_dir = Path(args.evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    artifact = evidence_dir / f"mp28-reactor-harness-{utc_stamp()}.json"
    artifact.write_text(json.dumps(evidence, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"harness: evidence written to {artifact}")
    return 0 if evidence.get("status") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
