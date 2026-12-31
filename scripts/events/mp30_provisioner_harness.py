#!/usr/bin/env python3
"""MP-30 real-Docker isolated harness for the desired-state Provisioner.

This harness proves the permanent-actor lifecycle against the real broker and
the real Docker daemon using ONLY the isolated smoke topic
``ai-factory.smoke.v1``. It never publishes to the operational topic and
never mutates Redpanda/Coolify infrastructure. It never touches containers
it did not create except the explicitly constructed foreign-conflict fixture,
which it removes itself at the end.

Isolation preconditions (the harness fails closed when they do not hold):

- Docker is reachable by the current user;
- no container named ``ai-factory-actor-reactor`` exists before the run
  (a pre-existing container of that name would be either production state
  the harness must never touch, or leftover state the operator must clear);
- the Kafka broker is reachable from inside containers (the Reactor actor
  image connects through ``host.docker.internal``).

Durable-bus preconditioning: the smoke topic is an append-only log, so a
previous harness run may have left an accepted-but-unretracted declaration.
Desired state is the replay-derived latest-declaration-wins projection, so a
leftover declaration would make the Provisioner create the container during
its own startup reconciliation and this run could no longer prove the full
declare → create → start → healthy causal chain for ITS declaration. The
harness therefore retracts any leftover desired state through the bus before
the run begins; it never touches any container to do so (a leftover live
container fails the preflight above, by design).

Demonstrated evidence (done-criteria behaviors):

1. a valid Reactor declaration results in exactly one running managed
   container with acceptance, creation, start, and healthy facts in causal
   order;
2. killing that container externally leads to bounded automatic restart and
   corresponding lifecycle facts;
3. retracting the declaration stops and removes the container with facts;
4. restarting the Provisioner process mid-life produces no duplicate
   container and no repeated mutations after replay reconciliation;
5. a manually created conflicting container produces an ``instance_blocked``
   fact and zero mutations against it;
6. redeclaration with a new pinned version replaces the container;
7. invalid declarations (unknown asset, bad config) produce loud rejection
   facts and no Docker mutation;

The broker advertises ``lenovo.local:9092`` (mDNS-only, unresolvable inside
containers), so every Reactor declaration the harness publishes pins
``lenovo.local:host-gateway`` through the contractual ``extra_hosts`` key —
environment-specific data lives in the declaration, never hardcoded in the
Provisioner implementation.
8. the operator inventory output is consistent with reality, including the
   read-only unmanaged-image scan (the superseded v1 actor image appears
   there once the desired state pins v2).

The harness writes a JSON evidence artifact to ``.factory/evidence/mp30/``.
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
from ai_factory_runtime.provisioner import (  # noqa: E402
    MANAGED_LABEL,
    PROVISIONER_ACTOR_DECLARED,
    PROVISIONER_ACTOR_RETRACTED,
    PROVISIONER_DECLARATION_ACCEPTED,
    PROVISIONER_DECLARATION_REJECTED,
    PROVISIONER_INSTANCE_BLOCKED,
    PROVISIONER_INSTANCE_CREATED,
    PROVISIONER_INSTANCE_HEALTHY,
    PROVISIONER_INSTANCE_REMOVED,
    PROVISIONER_INSTANCE_STARTED,
    PROVISIONER_INSTANCE_STOPPED,
    AssetRegistry,
    Provisioner,
    ProvisionerConfig,
    SubprocessDockerClient,
    build_desired_state,
    managed_container_name,
    operator_inventory,
)

HARNESS_SOURCE = "urn:ai-factory:producer:mp30-provisioner-harness"
HARNESS_ACTOR = "urn:ai-factory:actor:machine.mp30-harness"
EVIDENCE_DIR = Path(".factory/evidence/mp30")

CONTAINER_NAME = managed_container_name("reactor")
IMAGE_V1 = "ai-factory-reactor:v1.0.0"
IMAGE_V2 = "ai-factory-reactor:v1.0.1"


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def docker_json(args: list[str]) -> Any:
    result = subprocess.run(
        ["docker", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args)} failed: {result.stderr.strip()}")
    return json.loads(result.stdout) if result.stdout.strip() else None


def bus_documents(bootstrap_servers: list[str], topic: str, timeout: float = 8.0) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for message in replay_events(topic, bootstrap_servers=bootstrap_servers, timeout_seconds=timeout):
        document = getattr(message, "document", None)
        if isinstance(document, dict):
            documents.append(document)
    return documents


def wait_for(predicate, timeout_seconds: float, description: str) -> Any:
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            result = predicate()
            if result:
                return result
        except Exception as error:  # noqa: BLE001 - retried until deadline
            last_error = error
        time.sleep(0.5)
    suffix = f"; last error: {last_error}" if last_error else ""
    raise TimeoutError(f"timed out waiting for {description}{suffix}")


def facts_of_type(documents: list[dict[str, Any]], event_type: str, **payload_match: Any) -> list[dict[str, Any]]:
    matched = []
    for document in documents:
        if document.get("type") != event_type:
            continue
        data = document.get("data", {})
        if all(data.get(key) == value for key, value in payload_match.items()):
            matched.append(document)
    return matched


def facts_correlated_with(
    documents: list[dict[str, Any]],
    event_type: str,
    correlation_id: str,
    **payload_match: Any,
) -> list[dict[str, Any]]:
    """Facts whose correlation chain roots in the given event.

    The durable smoke topic accumulates facts across runs, so a rerun must
    attribute facts to ITS OWN triggering events instead of accepting any
    stale fact of the right type. A lifecycle fact published during a
    reconciliation pass triggered by event X carries X's id as
    ``correlationid``.
    """
    matched = []
    for document in documents:
        if document.get("type") != event_type:
            continue
        if document.get("correlationid") != correlation_id:
            continue
        data = document.get("data", {})
        if all(data.get(key) == value for key, value in payload_match.items()):
            matched.append(document)
    return matched


def reactor_running_container() -> dict[str, Any] | None:
    """The single ai-factory-actor-reactor container as live Docker truth."""
    try:
        inspected = docker_json(["inspect", CONTAINER_NAME])
    except RuntimeError:
        return None
    if not inspected:
        return None
    state = inspected[0].get("State", {})
    config = inspected[0].get("Config", {})
    return {
        "id": inspected[0].get("Id", ""),
        "state": state.get("Status"),
        "image": config.get("Image", ""),
        "labels": config.get("Labels") or {},
        "running": state.get("Status") == "running",
    }


class ProvisionerThread:
    """Run a real Provisioner service instance in a thread against the real broker."""

    def __init__(self, bootstrap_servers: tuple[str, ...], topic: str, group_suffix: str):
        self.config = ProvisionerConfig(
            topic=topic,
            bootstrap_servers=bootstrap_servers,
            group_id=f"ai-factory-provisioner-mp30-{group_suffix}",
            poll_seconds=0.2,
            reconcile_seconds=1.0,
            max_restart_attempts=5,
            backoff_base_seconds=1.0,
        )
        self.docker = SubprocessDockerClient()
        self.registry = AssetRegistry.load()
        self.provisioner = Provisioner(self.config, registry=self.registry, docker_client=self.docker)
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.provisioner.run_forever()
        except BaseException as error:  # noqa: BLE001 - recorded for harness evidence
            self.error = error

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.provisioner.close()
        self.thread.join(timeout=10)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mp30-provisioner-harness")
    parser.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    parser.add_argument("--image-v1", default=IMAGE_V1)
    parser.add_argument("--image-v2", default=IMAGE_V2)
    parser.add_argument("--actor-bootstrap-servers", default="host.docker.internal:29092")
    parser.add_argument(
        "--extra-host",
        action="append",
        default=["lenovo.local:host-gateway"],
        help=(
            "hostname:gateway-or-ip mapping pinned into the harness Reactor declarations "
            "through the contractual extra_hosts key (repeatable). Default pins "
            "lenovo.local:host-gateway because the broker advertises lenovo.local:9092, "
            "which is mDNS-only and unresolvable inside containers."
        ),
    )
    args = parser.parse_args(argv)

    bootstrap_raw = os.environ.get(BOOTSTRAP_SERVERS_ENV, "")
    servers = [part.strip() for part in bootstrap_raw.split(",") if part.strip()]
    if not servers:
        print(f"harness: missing {BOOTSTRAP_SERVERS_ENV}", file=sys.stderr)
        return 2

    topic = SMOKE_TOPIC
    run_label = uuid.uuid4().hex[:8]
    evidence: dict[str, Any] = {
        "harness": "mp30-provisioner",
        "started_at": utc_stamp(),
        "topic": topic,
        "run_label": run_label,
        "isolation": (
            "isolated smoke topic only; no operational-topic publication; no Redpanda/Coolify "
            "mutation; the only non-harness container touched is the explicitly constructed "
            "foreign-conflict fixture, removed by the harness itself"
        ),
        "bootstrap_servers": servers,
        "steps": [],
    }

    def step(name: str, **fields: Any) -> None:
        evidence["steps"].append({"step": name, **fields})
        print(f"harness: {name}: {json.dumps(fields, sort_keys=True, default=str)[:240]}", flush=True)

    steps_passed: list[str] = []
    provisioner: ProvisionerThread | None = None
    publisher: EventPublisher | None = None
    foreign_created = False

    try:
        # --- Phase 0: preflight isolation checks -----------------------------
        SubprocessDockerClient().check_available()
        step("docker-available")
        existing = reactor_running_container()
        if existing is not None:
            raise RuntimeError(
                f"preflight isolation failure: container {CONTAINER_NAME!r} already exists; "
                "the harness never touches containers it did not create"
            )
        step("preflight-no-conflicting-container")

        # --- Phase 0.5: precondition the durable bus ------------------------
        # The smoke topic is an append-only log. A previous run may have left
        # an accepted-but-unretracted declaration; desired state is the
        # replay-derived latest-wins projection, so the Provisioner would
        # create the container during its own startup reconciliation and this
        # run could no longer prove the declare → create → start → healthy
        # causal chain for ITS OWN declaration. Retract leftover desired
        # state through the bus only: no container is ever touched here (a
        # leftover live container already failed the preflight above).
        publisher = EventPublisher(topic=topic)
        leftover_docs = bus_documents(servers, topic)
        leftover_desired = sorted(build_desired_state(leftover_docs))
        for actor_type in leftover_desired:
            publisher.publish(
                construct_event(
                    type=PROVISIONER_ACTOR_RETRACTED,
                    source=HARNESS_SOURCE,
                    actor=HARNESS_ACTOR,
                    data={"actor_type": actor_type},
                )
            )
        step("bus-preconditioned", leftover_desired_actor_types=leftover_desired)

        # --- Phase 1: declare → exactly one running container ----------------
        provisioner = ProvisionerThread(tuple(servers), topic, "first")
        provisioner.start()
        time.sleep(2.0)
        if provisioner.error is not None:
            raise RuntimeError(f"provisioner failed at startup: {provisioner.error}")
        step("provisioner-started", instance="first")

        decl = construct_event(
            type=PROVISIONER_ACTOR_DECLARED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "actor_type": "reactor",
                "image_ref": args.image_v1,
                "config": {"topic": topic, "bootstrap_servers": args.actor_bootstrap_servers},
                "extra_hosts": list(args.extra_host),
            },
        )
        publisher.publish(decl)
        step("declaration-published", image_ref=args.image_v1, declaration_id=decl["id"])

        def container_running_managed() -> dict[str, Any] | bool:
            container = reactor_running_container()
            if container and container["running"] and container["labels"].get(MANAGED_LABEL) == "true":
                return container
            return False

        running = wait_for(
            container_running_managed, args.timeout_seconds, "managed reactor container running"
        )
        step(
            "container-running",
            container_id=running["id"],
            labels_managed=True,
        )

        def healthy_fact_for(container_id: str):
            """Healthy facts for THIS container incarnation (stale facts from
            earlier runs carry other container ids and must not match)."""

            def predicate() -> dict[str, Any] | bool:
                docs = bus_documents(servers, topic)
                facts = facts_of_type(
                    docs, PROVISIONER_INSTANCE_HEALTHY, actor_type="reactor", container_id=container_id
                )
                return facts[-1] if facts else False

            return predicate

        healthy = wait_for(
            healthy_fact_for(running["id"]), args.timeout_seconds, "instance_healthy fact"
        )
        docs = bus_documents(servers, topic)
        acceptance = facts_of_type(docs, PROVISIONER_DECLARATION_ACCEPTED, declaration_id=decl["id"])
        created = facts_correlated_with(
            docs, PROVISIONER_INSTANCE_CREATED, decl["id"], actor_type="reactor"
        )
        started = facts_correlated_with(
            docs, PROVISIONER_INSTANCE_STARTED, decl["id"], actor_type="reactor"
        )
        if len(acceptance) != 1 or len(created) < 1 or len(started) < 1:
            raise AssertionError(
                f"expected acceptance/created/started facts for this declaration, got "
                f"{len(acceptance)}/{len(created)}/{len(started)}"
            )
        # Causal order in the single-partition log: acceptance caused by the
        # declaration; created/started caused by a reconcile_started caused by
        # the declaration; healthy observed for the new container afterwards.
        positions = {
            "acceptance": docs.index(acceptance[0]),
            "created": docs.index(created[0]),
            "started": docs.index(started[0]),
            "healthy": docs.index(healthy),
        }
        causal_ok = (
            acceptance[0]["causationid"] == decl["id"]
            and created[0]["correlationid"] == decl["id"]
            and positions["acceptance"] < positions["created"] < positions["started"] < positions["healthy"]
        )
        step(
            "causal-order-verified",
            acceptance_causation=acceptance[0]["causationid"] == decl["id"],
            created_correlation_rooted_in_declaration=created[0]["correlationid"] == decl["id"],
            log_positions=positions,
            healthy_fact_id=healthy["id"],
        )
        if not causal_ok:
            raise AssertionError("bus facts are not in the required causal order")
        steps_passed.append("declare-running-causal-facts")

        # --- Phase 2: external kill → bounded restart -------------------------
        killed_container_id = running["id"]
        started_ids_before_kill = {
            fact["id"]
            for fact in facts_of_type(
                bus_documents(servers, topic), PROVISIONER_INSTANCE_STARTED, actor_type="reactor"
            )
        }
        subprocess.run(
            ["docker", "kill", CONTAINER_NAME],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
            check=True,
        )
        step("container-killed-externally", container_id=killed_container_id)

        def restarted_fact() -> dict[str, Any] | bool:
            # A NEW started fact (not present before the kill) carrying a
            # restart attempt: stale restart facts from earlier runs must not
            # satisfy this check.
            docs = bus_documents(servers, topic)
            restarts = [
                fact
                for fact in facts_of_type(docs, PROVISIONER_INSTANCE_STARTED, actor_type="reactor")
                if fact["id"] not in started_ids_before_kill
                and fact["data"].get("restart_attempt", 0) >= 1
            ]
            return restarts[-1] if restarts else False

        restart = wait_for(restarted_fact, args.timeout_seconds, "bounded restart after external kill")
        wait_for(
            container_running_managed, args.timeout_seconds, "container running again after restart"
        )
        step(
            "bounded-restart-verified",
            restart_attempt=restart["data"]["restart_attempt"],
            container_id=restart["data"]["container_id"],
        )
        steps_passed.append("kill-bounded-restart")

        # --- Phase 3: retract → stopped and removed ---------------------------
        retract = construct_event(
            type=PROVISIONER_ACTOR_RETRACTED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={"actor_type": "reactor"},
        )
        publisher.publish(retract)
        step("retraction-published")

        def container_gone() -> bool:
            return reactor_running_container() is None

        def removed_fact_for(event_id: str):
            def predicate() -> dict[str, Any] | bool:
                docs = bus_documents(servers, topic)
                removed = facts_correlated_with(
                    docs, PROVISIONER_INSTANCE_REMOVED, event_id, actor_type="reactor"
                )
                return removed[-1] if removed else False

            return predicate

        wait_for(
            removed_fact_for(retract["id"]),
            args.timeout_seconds,
            "instance_removed fact caused by this retraction",
        )
        wait_for(container_gone, args.timeout_seconds, "managed container removed after retraction")
        docs = bus_documents(servers, topic)
        stopped = facts_correlated_with(
            docs, PROVISIONER_INSTANCE_STOPPED, retract["id"], actor_type="reactor"
        )
        if not stopped:
            raise AssertionError("retraction did not produce a stopped fact")
        step(
            "retraction-verified",
            stopped_facts=len(stopped),
            removed_facts=len(
                facts_correlated_with(
                    docs, PROVISIONER_INSTANCE_REMOVED, retract["id"], actor_type="reactor"
                )
            ),
        )
        steps_passed.append("retract-stop-remove")

        # --- Phase 4: provisioner restart mid-life → no duplication ----------
        decl2 = construct_event(
            type=PROVISIONER_ACTOR_DECLARED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "actor_type": "reactor",
                "image_ref": args.image_v1,
                "config": {"topic": topic, "bootstrap_servers": args.actor_bootstrap_servers},
                "extra_hosts": list(args.extra_host),
            },
        )
        publisher.publish(decl2)
        running2 = wait_for(
            container_running_managed, args.timeout_seconds, "container running again after redeclare"
        )
        wait_for(
            healthy_fact_for(running2["id"]),
            args.timeout_seconds,
            "healthy fact for the redeclared container",
        )

        provisioner.stop()
        step("provisioner-stopped", instance="first")
        docs_before = bus_documents(servers, topic)
        created_before = len(facts_of_type(docs_before, PROVISIONER_INSTANCE_CREATED, actor_type="reactor"))
        removed_before = len(facts_of_type(docs_before, PROVISIONER_INSTANCE_REMOVED, actor_type="reactor"))

        provisioner = ProvisionerThread(tuple(servers), topic, "second")
        provisioner.start()
        time.sleep(5.0)  # allow full replay + startup reconcile
        if provisioner.error is not None:
            raise RuntimeError(f"restarted provisioner failed: {provisioner.error}")

        running_after = wait_for(
            container_running_managed, args.timeout_seconds, "still exactly one container after restart"
        )
        docs_after = bus_documents(servers, topic)
        created_after = len(facts_of_type(docs_after, PROVISIONER_INSTANCE_CREATED, actor_type="reactor"))
        removed_after = len(facts_of_type(docs_after, PROVISIONER_INSTANCE_REMOVED, actor_type="reactor"))
        duplicated = (
            running_after["id"] != running2["id"]
            or created_after != created_before
            or removed_after != removed_before
        )
        step(
            "provisioner-restart-idempotence",
            same_container=running_after["id"] == running2["id"],
            created_facts_before=created_before,
            created_facts_after=created_after,
            removed_facts_before=removed_before,
            removed_facts_after=removed_after,
            duplicated=duplicated,
        )
        if duplicated:
            raise AssertionError("provisioner restart duplicated containers or mutations")
        steps_passed.append("restart-idempotence")

        # --- Phase 5: foreign container → blocked, zero mutations -------------
        # Retract while a Provisioner is still running: the retraction must be
        # consumed and reconciled, otherwise nothing would ever remove the
        # managed container and the foreign-conflict fixture could not be
        # created. Only after the removal is observed is the service stopped.
        retract2 = construct_event(
            type=PROVISIONER_ACTOR_RETRACTED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={"actor_type": "reactor"},
        )
        publisher.publish(retract2)
        wait_for(
            removed_fact_for(retract2["id"]),
            args.timeout_seconds,
            "managed container removed before the foreign test",
        )
        wait_for(container_gone, args.timeout_seconds, "container gone before the foreign test")
        provisioner.stop()
        step("provisioner-stopped-before-foreign", instance="second")

        subprocess.run(
            [
                "docker", "run", "-d", "--name", CONTAINER_NAME,
                "--entrypoint", "sleep", args.image_v1, "600",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            check=True,
        )
        foreign_created = True
        foreign = reactor_running_container()
        step("foreign-container-created", container_id=foreign["id"], managed_label=False)

        provisioner = ProvisionerThread(tuple(servers), topic, "third")
        provisioner.start()
        time.sleep(2.0)
        if provisioner.error is not None:
            raise RuntimeError(f"third provisioner failed at startup: {provisioner.error}")
        decl3 = construct_event(
            type=PROVISIONER_ACTOR_DECLARED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "actor_type": "reactor",
                "image_ref": args.image_v1,
                "config": {"topic": topic, "bootstrap_servers": args.actor_bootstrap_servers},
                "extra_hosts": list(args.extra_host),
            },
        )
        publisher.publish(decl3)

        def blocked_fact() -> dict[str, Any] | bool:
            # The blocked fact published for THIS declaration: a fresh
            # Provisioner must report the foreign container as blocked without
            # mutating it, and stale blocked facts from earlier runs must not
            # satisfy the check.
            docs = bus_documents(servers, topic)
            blocked = facts_correlated_with(
                docs, PROVISIONER_INSTANCE_BLOCKED, decl3["id"], actor_type="reactor"
            )
            return blocked[-1] if blocked else False

        blocked = wait_for(blocked_fact, args.timeout_seconds, "instance_blocked fact for foreign container")
        foreign_after = reactor_running_container()
        foreign_untouched = (
            foreign_after is not None
            and foreign_after["id"] == foreign["id"]
            and foreign_after["running"]
            and foreign_after["labels"].get(MANAGED_LABEL) != "true"
        )
        step(
            "foreign-blocked-verified",
            blocked_fact_id=blocked["id"],
            foreign_container_untouched=foreign_untouched,
        )
        if not foreign_untouched:
            raise AssertionError("the provisioner mutated the foreign container")
        steps_passed.append("foreign-blocked-no-mutation")

        # Harness removes its own foreign fixture, then convergence proceeds.
        subprocess.run(
            ["docker", "rm", "-f", CONTAINER_NAME],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
            check=True,
        )
        foreign_created = False
        converged = wait_for(
            container_running_managed, args.timeout_seconds, "managed container after foreign removal"
        )
        step("convergence-after-foreign-removal", container_id=converged["id"])
        wait_for(
            healthy_fact_for(converged["id"]),
            args.timeout_seconds,
            "healthy fact for the converged container",
        )

        # --- Phase 6: redeclaration with new version → replacement ------------
        decl4 = construct_event(
            type=PROVISIONER_ACTOR_DECLARED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "actor_type": "reactor",
                "image_ref": args.image_v2,
                "config": {"topic": topic, "bootstrap_servers": args.actor_bootstrap_servers},
                "extra_hosts": list(args.extra_host),
            },
        )
        publisher.publish(decl4)
        step("redeclaration-published", image_ref=args.image_v2)

        def replaced_container() -> dict[str, Any] | bool:
            container = reactor_running_container()
            if (
                container
                and container["running"]
                and container["image"] == args.image_v2
                and container["labels"].get(MANAGED_LABEL) == "true"
            ):
                return container
            return False

        replaced = wait_for(replaced_container, args.timeout_seconds, "replacement container with new image")

        def created_fact_for(event_id: str):
            def predicate() -> dict[str, Any] | bool:
                docs = bus_documents(servers, topic)
                created_facts = facts_correlated_with(
                    docs, PROVISIONER_INSTANCE_CREATED, event_id, actor_type="reactor"
                )
                return created_facts[-1] if created_facts else False

            return predicate

        replacement_created = wait_for(
            created_fact_for(decl4["id"]),
            args.timeout_seconds,
            "instance_created fact caused by the redeclaration",
        )
        docs = bus_documents(servers, topic)
        replacement_removed = facts_correlated_with(
            docs, PROVISIONER_INSTANCE_REMOVED, decl4["id"], actor_type="reactor"
        )
        if not replacement_removed:
            raise AssertionError("replacement did not remove the old container with a fact")
        step(
            "replacement-verified",
            new_container_id=replaced["id"],
            new_image=replaced["image"],
            created_fact_id=replacement_created["id"],
            removed_facts=len(replacement_removed),
        )
        steps_passed.append("upgrade-by-redeclaration")

        # --- Phase 7: invalid declarations → loud rejection, no mutation ------
        invalid_unknown = construct_event(
            type=PROVISIONER_ACTOR_DECLARED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "actor_type": "no-such-asset",
                "image_ref": "some-image:v1",
                "config": {"x": "y"},
            },
        )
        publisher.publish(invalid_unknown)
        invalid_config = construct_event(
            type=PROVISIONER_ACTOR_DECLARED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={
                "actor_type": "reactor",
                "image_ref": "ai-factory-reactor:latest",
                "config": {"topic": topic},
            },
        )
        publisher.publish(invalid_config)

        def unknown_rejected() -> dict[str, Any] | bool:
            docs = bus_documents(servers, topic)
            rejections = facts_of_type(
                docs, PROVISIONER_DECLARATION_REJECTED, declaration_id=invalid_unknown["id"]
            )
            return rejections[-1] if rejections else False

        rejection_unknown = wait_for(unknown_rejected, args.timeout_seconds, "rejection of unknown asset")

        def config_rejected() -> dict[str, Any] | bool:
            docs = bus_documents(servers, topic)
            rejections = facts_of_type(
                docs, PROVISIONER_DECLARATION_REJECTED, declaration_id=invalid_config["id"]
            )
            return rejections[-1] if rejections else False

        rejection_config = wait_for(config_rejected, args.timeout_seconds, "rejection of invalid config")
        still_running = reactor_running_container()
        step(
            "invalid-declarations-rejected",
            unknown_reason=rejection_unknown["data"]["rejection_reason"],
            config_reason=rejection_config["data"]["rejection_reason"],
            container_unchanged=(
                still_running is not None
                and still_running["id"] == replaced["id"]
                and still_running["running"]
            ),
        )
        if still_running is None or still_running["id"] != replaced["id"]:
            raise AssertionError("invalid declarations mutated the managed container")
        steps_passed.append("invalid-declarations-loud-rejection")

        # --- Phase 8: inventory consistent with reality ----------------------
        docs = bus_documents(servers, topic)
        inventory = operator_inventory(
            docs,
            SubprocessDockerClient(),
            AssetRegistry.load(),
            topic=topic,
        )
        desired_types = sorted(row["actor_type"] for row in inventory["desired_actors"])
        managed_reactor = next(
            (row for row in inventory["managed_instances"] if row["actor_type"] == "reactor"),
            None,
        )
        unmanaged_image_refs = sorted(row["image_ref"] for row in inventory["unmanaged_factory_images"])
        inventory_consistent = (
            desired_types == ["reactor"]
            and managed_reactor is not None
            and managed_reactor["bus_state"] == "healthy"
            and managed_reactor["live_docker_state"] == "running"
            and managed_reactor["live_container_id"] == replaced["id"]
            # The superseded v1 image is real local Docker state the
            # provisioner does not manage: the read-only unmanaged-image
            # scan must surface it, and the pinned v2 desired image must
            # not be double-listed as unmanaged.
            and args.image_v1 in unmanaged_image_refs
            and args.image_v2 not in unmanaged_image_refs
        )
        step(
            "inventory-consistent",
            desired_types=desired_types,
            bus_state=managed_reactor["bus_state"] if managed_reactor else None,
            live_state=managed_reactor["live_docker_state"] if managed_reactor else None,
            unmanaged_image_refs=unmanaged_image_refs,
            consistent=inventory_consistent,
        )
        if not inventory_consistent:
            raise AssertionError("operator inventory inconsistent with reality")
        evidence["inventory"] = inventory
        steps_passed.append("inventory-consistent")

        # --- Cleanup: retract and stop ----------------------------------------
        cleanup_retract = construct_event(
            type=PROVISIONER_ACTOR_RETRACTED,
            source=HARNESS_SOURCE,
            actor=HARNESS_ACTOR,
            data={"actor_type": "reactor"},
        )
        publisher.publish(cleanup_retract)
        wait_for(container_gone, args.timeout_seconds, "final cleanup container removal")
        step("cleanup-complete")
        evidence["status"] = "pass"
        evidence["steps_passed"] = steps_passed

    except BaseException as error:  # noqa: BLE001 - harness evidence records failure honestly
        evidence["status"] = "fail"
        evidence["failure"] = f"{type(error).__name__}: {error}"
        evidence["steps_passed"] = steps_passed
        print(f"harness: FAIL: {type(error).__name__}: {error}", file=sys.stderr)
    finally:
        if provisioner is not None:
            try:
                provisioner.stop()
            except Exception:
                pass
        if publisher is not None:
            try:
                publisher.close()
            except Exception:
                pass
        if foreign_created:
            subprocess.run(
                ["docker", "rm", "-f", CONTAINER_NAME],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
            )
        # Final safety: remove the harness-created managed container if a
        # failure left it behind. Only the exact managed name is touched and
        # only when it carries the provisioner managed label.
        try:
            leftover = reactor_running_container()
            if leftover is not None and leftover["labels"].get(MANAGED_LABEL) == "true":
                subprocess.run(
                    ["docker", "rm", "-f", CONTAINER_NAME],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=30,
                    check=False,
                )
        except Exception:
            pass

    evidence_dir = Path(args.evidence_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    artifact = evidence_dir / f"mp30-provisioner-harness-{utc_stamp()}.json"
    artifact.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    print(f"harness: evidence written to {artifact}")
    return 0 if evidence.get("status") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
