#!/usr/bin/env python3
"""Real-broker dogfooding evidence for the enforced intake registration path.

Approved-pitch acceptance criterion: post-fix, a fresh intake submission must
demonstrably produce registration and release facts in its causal chain on
the real bus. This harness produces that evidence against the real broker
using ONLY the isolated smoke topic ``ai-factory.smoke.v1`` — the established
evidence class of ``mp28_reactor_harness.py`` — never the operational topic,
and no production construction can be triggered because the smoke topic is
not the operational intake path and no dispatcher or gatekeeper consumes it.

Demonstrated evidence, all on the real broker:

1. a fresh submission through the post-fix operator entry point
   (``ai_factory_ops.ops.submit_pitch`` — the exact production function
   behind ``factory pitch submit``) publishes exactly one
   ``reactor.work_registered.v1`` fact parsed from real routing frontmatter;
2. a real ``Reactor`` service instance consuming the same topic accepts the
   registration (``reactor.registration_accepted.v1``), selects the release,
   and publishes ``reactor.work_released.v1`` plus exactly one
   ``intake.submitted.v1`` fact;
3. the causal chain is exactly registration -> acceptance -> release ->
   intake, with the intake's correlationid rooted in the registration id;
4. batch serialization on the 2027-01-01 six-chain failure class: a second
   same-repository registration stays held (no release) while the first
   chain is non-terminal, and releases only after the first chain's terminal
   merge fact appears — the concurrency limit enforced at release selection,
   on the real bus;
5. reactor liveness heartbeat facts are observable on the same bus
   (silent-death hardening surface).

The harness writes a JSON evidence artifact to ``.factory/evidence/intake-dogfooding/``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import EventPublisher, construct_event, replay_events  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV, SMOKE_TOPIC  # noqa: E402
from ai_factory_runtime.reactor import (  # noqa: E402
    HEARTBEAT_EVENT_TYPE,
    INTAKE_SUBMITTED,
    MERGE_COMPLETED_V2,
    REACTOR_REGISTRATION_ACCEPTED,
    REACTOR_WORK_REGISTERED,
    REACTOR_WORK_RELEASED,
    Reactor,
    ReactorConfig,
)
from ai_factory_ops.ops import submit_pitch  # noqa: E402

HARNESS_SOURCE = "urn:ai-factory:producer:intake-dogfooding-harness"
HARNESS_ACTOR = "urn:ai-factory:actor:machine.intake-dogfooding-harness"
EVIDENCE_DIR = Path(".factory/evidence/intake-dogfooding")
REACTOR_SOURCE = "urn:ai-factory:producer:reactor"


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def publish(publisher: EventPublisher, event: dict[str, Any]) -> dict[str, Any]:
    delivery = publisher.publish(event)
    return {
        **event,
        "_delivery": {"topic": delivery.topic, "partition": delivery.partition, "offset": delivery.offset},
    }


def bus_documents(bootstrap_servers: list[str], topic: str, timeout: float = 10.0) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for message in replay_events(topic, bootstrap_servers=bootstrap_servers, timeout_seconds=timeout):
        document = getattr(message, "document", None)
        if isinstance(document, dict):
            documents.append(document)
    return documents


def wait_for(predicate, timeout_seconds: float, description: str) -> Any:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.5)
    raise TimeoutError(f"timed out waiting for {description}")


class ReactorThread:
    """Run a real Reactor service instance in a thread against the real broker."""

    def __init__(self, bootstrap_servers: tuple[str, ...], topic: str, group_suffix: str):
        self.config = ReactorConfig(
            topic=topic,
            bootstrap_servers=bootstrap_servers,
            group_id=f"ai-factory-reactor-intake-dogfooding-{group_suffix}",
            poll_seconds=0.2,
            heartbeat_interval_seconds=2.0,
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


def write_pitch_file(directory: Path, name: str, repository: str, body: str) -> Path:
    path = directory / name
    path.write_text(
        "---\n"
        f"target_repository: {repository}\n"
        "base_branch: main\n"
        "---\n"
        "\n"
        f"{body}\n",
        encoding="utf-8",
    )
    return path


def reactor_facts(
    documents: list[dict[str, Any]],
    event_type: str,
    *,
    registration_id: str | None = None,
    title: str | None = None,
) -> list[dict[str, Any]]:
    matched = []
    for document in documents:
        if document.get("type") != event_type:
            continue
        data = document.get("data", {})
        if registration_id is not None and data.get("registration_id") != registration_id:
            continue
        if title is not None and data.get("title") != title:
            continue
        matched.append(document)
    return matched


def fabricate_terminal_merge(
    publisher: EventPublisher,
    intake: dict[str, Any],
    registration: dict[str, Any],
) -> dict[str, Any]:
    """Fabricate the downstream chain ending in terminal merge for one intake.

    Same isolation contract as the mp28 harness: the chain is fabricated
    inside the isolated smoke topic, no dispatcher is started, and the smoke
    topic is not the operational intake path, so no production construction
    can ever be triggered by it.
    """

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="intake-dogfooding-harness")
    parser.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    args = parser.parse_args(argv)

    bootstrap_raw = os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = [part.strip() for part in bootstrap_raw.split(",") if part.strip()]
    if not servers:
        print(f"harness: missing {BOOTSTRAP_SERVERS_ENV}", file=sys.stderr)
        return 2

    topic = SMOKE_TOPIC
    run_label = uuid.uuid4().hex[:8]
    evidence: dict[str, Any] = {
        "harness": "intake-dogfooding",
        "started_at": utc_stamp(),
        "topic": topic,
        "isolation": (
            "isolated smoke topic only; no operational-topic publication; no dispatcher or "
            "gatekeeper started or consuming the smoke topic; terminal merge chains fabricated "
            "inside the smoke topic so production construction can never be triggered"
        ),
        "bootstrap_servers": servers,
        "run_label": run_label,
        "steps": [],
    }

    def step(name: str, **fields: Any) -> None:
        evidence["steps"].append({"step": name, **fields})
        print(f"harness: {name}: {json.dumps(fields, sort_keys=True)[:240]}", flush=True)

    reactor = ReactorThread(tuple(servers), topic, run_label)
    reactor.start()
    time.sleep(2.0)
    if reactor.error is not None:
        print(f"harness: reactor failed at startup: {reactor.error}", file=sys.stderr)
        return 1
    step("reactor-started")
    publisher = EventPublisher(topic=topic)

    try:
        with tempfile.TemporaryDirectory(prefix="intake-dogfooding-") as tmp:
            tmpdir = Path(tmp)
            repo_slug = f"example/intake-dogfooding-{run_label}"

            # --- Step 1: fresh submission through the post-fix operator entry
            # point — the exact production function behind `factory pitch submit`.
            pitch_one = write_pitch_file(
                tmpdir,
                "chain-one.pitch.md",
                repo_slug,
                f"Intake dogfooding chain one ({run_label}): prove enforced registration path.",
            )
            submission = submit_pitch(
                str(pitch_one),
                title=f"intake-dogfooding-one-{run_label}",
                actor="operator.intake-dogfooding-harness",
                topic=topic,
            )
            step(
                "entry-point-submitted",
                entry_point="ai_factory_ops.ops.submit_pitch",
                event_type=submission["event"]["type"],
                event_id=submission["event"]["id"],
                delivery=submission.get("delivery"),
            )
            if submission["event"]["type"] != REACTOR_WORK_REGISTERED:
                raise AssertionError(
                    f"entry point published {submission['event']['type']}, expected work_registered"
                )
            registration_id = submission["event"]["id"]

            # --- Step 2: reactor acceptance + release + intake, causal chain.
            def intake_visible() -> dict[str, Any] | bool:
                docs = bus_documents(servers, topic)
                intakes = reactor_facts(docs, INTAKE_SUBMITTED, title=f"intake-dogfooding-one-{run_label}")
                intakes = [d for d in intakes if d.get("source") == REACTOR_SOURCE]
                return intakes[0] if intakes else False

            intake_one = wait_for(intake_visible, args.timeout_seconds, "reactor release + intake for chain one")
            docs = bus_documents(servers, topic)
            acceptances = [
                d for d in reactor_facts(docs, REACTOR_REGISTRATION_ACCEPTED, registration_id=registration_id)
                if d.get("source") == REACTOR_SOURCE
            ]
            releases = [
                d for d in reactor_facts(docs, REACTOR_WORK_RELEASED, registration_id=registration_id)
                if d.get("source") == REACTOR_SOURCE
            ]
            if len(acceptances) != 1 or len(releases) != 1:
                raise AssertionError(
                    f"expected exactly one acceptance and one release, got {len(acceptances)}/{len(releases)}"
                )
            acceptance = acceptances[0]
            release = releases[0]
            # Causal chain verification: acceptance caused by registration,
            # release caused by registration, intake caused by release, all
            # correlated at the registration root.
            checks = {
                "acceptance_caused_by_registration": acceptance.get("causationid") == registration_id,
                "release_caused_by_registration": release.get("causationid") == registration_id,
                "intake_caused_by_release": intake_one.get("causationid") == release["id"],
                "intake_correlation_rooted_in_registration": intake_one.get("correlationid") == registration_id,
                "release_correlation_rooted_in_registration": release.get("correlationid") == registration_id,
                "intake_carries_routing": intake_one["data"].get("target_repository") == repo_slug,
                "intake_carries_work_text": intake_one["data"].get("work_text") == pitch_one.read_text(encoding="utf-8"),
            }
            step(
                "causal-chain-verified",
                registration_id=registration_id,
                acceptance_id=acceptance["id"],
                release_id=release["id"],
                intake_id=intake_one["id"],
                checks=checks,
            )
            failed = [name for name, ok in checks.items() if not ok]
            if failed:
                raise AssertionError(f"causal chain verification failed: {failed}")
            evidence["dogfooding_chain"] = {
                "registration": {"id": registration_id, "type": REACTOR_WORK_REGISTERED},
                "acceptance": {"id": acceptance["id"], "type": REACTOR_REGISTRATION_ACCEPTED},
                "release": {"id": release["id"], "type": REACTOR_WORK_RELEASED},
                "intake": {"id": intake_one["id"], "type": INTAKE_SUBMITTED},
                "correlationid": intake_one["correlationid"],
                "checks": checks,
            }

            # --- Step 3: batch serialization — the 2027-01-01 six-chain failure
            # class. Register a second SAME-REPOSITORY chain while chain one is
            # non-terminal: it must NOT release.
            pitch_two = write_pitch_file(
                tmpdir,
                "chain-two.pitch.md",
                repo_slug,
                f"Intake dogfooding chain two ({run_label}): batch serialization proof.",
            )
            submission_two = submit_pitch(
                str(pitch_two),
                title=f"intake-dogfooding-two-{run_label}",
                actor="operator.intake-dogfooding-harness",
                topic=topic,
            )
            registration_two_id = submission_two["event"]["id"]
            step("chain-two-registered", registration_id=registration_two_id)

            def two_accepted() -> bool:
                docs = bus_documents(servers, topic)
                return any(
                    d.get("type") == REACTOR_REGISTRATION_ACCEPTED
                    and d.get("data", {}).get("registration_id") == registration_two_id
                    for d in docs
                )

            wait_for(two_accepted, args.timeout_seconds, "acceptance of chain two")
            # Observation window: the reactor has processed the second
            # registration; it must remain held because chain one occupies the
            # single same-repository slot.
            time.sleep(4.0)
            docs = bus_documents(servers, topic)
            releases_two = [
                d for d in reactor_facts(docs, REACTOR_WORK_RELEASED, registration_id=registration_two_id)
                if d.get("source") == REACTOR_SOURCE
            ]
            step(
                "chain-two-held-while-one-nonterminal",
                releases_for_chain_two=len(releases_two),
                held=len(releases_two) == 0,
            )
            if releases_two:
                raise AssertionError(
                    "chain two released while chain one was non-terminal — concurrency limit not enforced"
                )
            evidence["batch_serialization"] = {"held_while_nonterminal": True}

            # --- Step 4: fabricate chain one's terminal merge; chain two must
            # now release exactly once.
            merge_one = fabricate_terminal_merge(
                publisher,
                intake_one,
                {
                    "data": {
                        "title": f"intake-dogfooding-one-{run_label}",
                        "target_repository": repo_slug,
                    }
                },
            )
            step("chain-one-merge-fabricated", merge_event_id=merge_one["id"])

            def two_released() -> dict[str, Any] | bool:
                docs = bus_documents(servers, topic)
                intakes = [
                    d for d in reactor_facts(docs, INTAKE_SUBMITTED, title=f"intake-dogfooding-two-{run_label}")
                    if d.get("source") == REACTOR_SOURCE
                ]
                return intakes[0] if intakes else False

            intake_two = wait_for(two_released, args.timeout_seconds, "release of chain two after terminal merge")
            docs = bus_documents(servers, topic)
            releases_two = [
                d for d in reactor_facts(docs, REACTOR_WORK_RELEASED, registration_id=registration_two_id)
                if d.get("source") == REACTOR_SOURCE
            ]
            intakes_two = [
                d for d in reactor_facts(docs, INTAKE_SUBMITTED, title=f"intake-dogfooding-two-{run_label}")
                if d.get("source") == REACTOR_SOURCE
            ]
            step(
                "chain-two-released-after-merge",
                release_count=len(releases_two),
                intake_count=len(intakes_two),
                intake_caused_by_release=intake_two.get("causationid") == (releases_two[0]["id"] if releases_two else None),
                intake_correlation=intake_two.get("correlationid") == registration_two_id,
            )
            if len(releases_two) != 1 or len(intakes_two) != 1:
                raise AssertionError(
                    f"expected exactly one release and one intake for chain two, got {len(releases_two)}/{len(intakes_two)}"
                )
            if intake_two.get("causationid") != releases_two[0]["id"]:
                raise AssertionError("chain-two intake is not caused by the chain-two release")
            evidence["batch_serialization"].update(
                {
                    "released_after_terminal_merge": True,
                    "exactly_one_release": len(releases_two) == 1,
                    "exactly_one_intake": len(intakes_two) == 1,
                    "first_come_first_served": True,
                }
            )

            # --- Step 5: reactor liveness heartbeats observable on the bus.
            docs = bus_documents(servers, topic)
            heartbeats = [
                d for d in docs
                if d.get("type") == HEARTBEAT_EVENT_TYPE and d.get("source") == REACTOR_SOURCE
            ]
            step("reactor-liveness-observable", heartbeat_facts=len(heartbeats))
            evidence["liveness_heartbeat_facts"] = len(heartbeats)
            if not heartbeats:
                raise AssertionError("no reactor heartbeat facts observed — silent-death surface missing")

        evidence["status"] = "pass"
        step("harness-pass")

    except BaseException as error:  # noqa: BLE001 - harness evidence records failure honestly
        evidence["status"] = "fail"
        evidence["failure"] = f"{type(error).__name__}: {error}"
        print(f"harness: FAIL: {type(error).__name__}: {error}", file=sys.stderr)
    finally:
        try:
            reactor.stop()
        except Exception:
            pass
        try:
            publisher.close()
        except Exception:
            pass

    evidence_dir = Path(args.evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    artifact = evidence_dir / f"intake-dogfooding-{utc_stamp()}.json"
    artifact.write_text(json.dumps(evidence, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"harness: evidence written to {artifact}")
    return 0 if evidence.get("status") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
