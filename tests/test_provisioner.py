"""Offline deterministic evidence for the MP-30 Provisioner.

These tests never touch a broker or the Docker daemon. They drive the asset
registry, declaration validation, desired-state projection, and the full
reconciliation/supervision lifecycle through pure document lists plus
in-memory publisher/replay/docker doubles. Real-Docker lifecycle proof
belongs to the isolated harness in ``scripts/events/mp30_provisioner_harness.py``.
"""

from __future__ import annotations

import json
import subprocess
import unittest
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest import mock

from ai_factory_events import Contract, construct_event, validate_event
from ai_factory_runtime.provisioner import (
    MANAGED_LABEL,
    PROVISIONER_ACTOR_DECLARED,
    PROVISIONER_ACTOR_RETRACTED,
    PROVISIONER_DECLARATION_ACCEPTED,
    PROVISIONER_DECLARATION_REJECTED,
    PROVISIONER_INSTANCE_BLOCKED,
    PROVISIONER_INSTANCE_CREATED,
    PROVISIONER_INSTANCE_DEGRADED,
    PROVISIONER_INSTANCE_HEALTHY,
    PROVISIONER_INSTANCE_REMOVED,
    PROVISIONER_INSTANCE_STARTED,
    PROVISIONER_INSTANCE_STOPPED,
    PROVISIONER_RECONCILE_COMPLETED,
    PROVISIONER_RECONCILE_STARTED,
    AssetRegistry,
    ContainerInfo,
    DesiredActor,
    ImageInfo,
    Provisioner,
    ProvisionerConfig,
    ProvisionerError,
    SubprocessDockerClient,
    build_desired_state,
    derive_restart_attempts,
    docker_stderr_reports_missing,
    evaluate_declaration,
    image_ref_is_pinned,
    known_actor_types,
    managed_container_name,
    operator_inventory,
    default_asset_registry_path,
)

SOURCE = "urn:ai-factory:producer:test-provisioner"
ACTOR = "urn:ai-factory:actor:test.operator"

REACTOR_IMAGE = "ai-factory-reactor:v1.0.0"
REACTOR_CONFIG = {"topic": "ai-factory.events.v1", "bootstrap_servers": "localhost:9092"}


def fixed_time() -> str:
    return "2026-12-29T00:00:00Z"


def declaration(
    actor_type: str = "reactor",
    image_ref: str = REACTOR_IMAGE,
    config: dict[str, str] | None = None,
    *,
    event_id: str | None = None,
    extra_hosts: list[str] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "actor_type": actor_type,
        "image_ref": image_ref,
        "config": dict(config if config is not None else REACTOR_CONFIG),
    }
    if extra_hosts is not None:
        data["extra_hosts"] = list(extra_hosts)
    return construct_event(
        type=PROVISIONER_ACTOR_DECLARED,
        source=SOURCE,
        actor=ACTOR,
        id=event_id or str(uuid.uuid4()),
        time=fixed_time(),
        data=data,
    )


def retraction(actor_type: str = "reactor") -> dict[str, Any]:
    return construct_event(
        type=PROVISIONER_ACTOR_RETRACTED,
        source=SOURCE,
        actor=ACTOR,
        time=fixed_time(),
        data={"actor_type": actor_type},
    )


def docker_time(unix: float) -> str:
    return datetime.fromtimestamp(unix, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000000Z")


class FakeClock:
    def __init__(self, start: float = 1_800_000_000.0):
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


@dataclass
class FakeContainer:
    container_id: str
    name: str
    image_ref: str
    labels: dict[str, str]
    state: str
    started_at: str | None = None
    finished_at: str | None = None

    def info(self) -> ContainerInfo:
        return ContainerInfo(
            container_id=self.container_id,
            name=self.name,
            image_ref=self.image_ref,
            state=self.state,
            labels=dict(self.labels),
            started_at=self.started_at,
            finished_at=self.finished_at,
        )


class FakeDockerClient:
    """In-memory Docker double recording every mutation for assertions."""

    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.by_name: dict[str, FakeContainer] = {}
        self.by_id: dict[str, FakeContainer] = {}
        self.images: list[ImageInfo] = []
        self.create_calls: list[dict[str, Any]] = []
        self.start_calls: list[str] = []
        self.stop_calls: list[str] = []
        self.remove_calls: list[str] = []
        self.foreign_mutations: list[str] = []

    def check_available(self) -> None:
        pass

    def inspect(self, identifier: str) -> ContainerInfo | None:
        container = self.by_name.get(identifier) or self.by_id.get(identifier)
        return container.info() if container else None

    def create_container(
        self,
        *,
        name: str,
        image_ref: str,
        labels: dict[str, str],
        environment: dict[str, str],
        memory_mb: int | None,
        cpu_shares: int | None,
        extra_hosts: tuple[str, ...] = (),
    ) -> str:
        if name in self.by_name:
            raise ProvisionerError(f"container name {name!r} already in use")
        if image_ref.endswith(":missing"):
            raise ProvisionerError(f"docker create failed: image {image_ref!r} not found")
        container = FakeContainer(
            container_id="fake" + uuid.uuid4().hex[:16] + "0" * 43,
            name=name,
            image_ref=image_ref,
            labels=dict(labels),
            state="created",
        )
        self.by_name[name] = container
        self.by_id[container.container_id] = container
        self.create_calls.append(
            {
                "name": name,
                "image_ref": image_ref,
                "labels": dict(labels),
                "environment": dict(environment),
                "extra_hosts": tuple(extra_hosts),
            }
        )
        return container.container_id

    def start_container(self, container_id: str) -> None:
        container = self.by_id.get(container_id)
        if container is None:
            raise ProvisionerError(f"no such container {container_id!r}")
        if container.labels.get(MANAGED_LABEL) != "true" and container.name.startswith("ai-factory-actor-"):
            self.foreign_mutations.append(f"start:{container_id}")
        container.state = "running"
        container.started_at = docker_time(self.clock())
        self.start_calls.append(container_id)

    def stop_container(self, container_id: str, timeout_seconds: int) -> None:
        container = self.by_id.get(container_id)
        if container is None:
            raise ProvisionerError(f"no such container {container_id!r}")
        if container.labels.get(MANAGED_LABEL) != "true":
            self.foreign_mutations.append(f"stop:{container_id}")
        container.state = "exited"
        container.finished_at = docker_time(self.clock())
        self.stop_calls.append(container_id)

    def remove_container(self, container_id: str, *, force: bool) -> None:
        container = self.by_id.get(container_id)
        if container is None:
            raise ProvisionerError(f"no such container {container_id!r}")
        if container.labels.get(MANAGED_LABEL) != "true":
            self.foreign_mutations.append(f"remove:{container_id}")
        del self.by_name[container.name]
        del self.by_id[container_id]
        self.remove_calls.append(container_id)

    def list_containers(self) -> list[ContainerInfo]:
        return [container.info() for container in self.by_name.values()]

    def list_images(self) -> list[ImageInfo]:
        return list(self.images)

    # -- test helpers --------------------------------------------------------

    def kill(self, name: str) -> None:
        """Simulate external container death (the done-criteria kill probe)."""
        container = self.by_name[name]
        container.state = "exited"
        container.finished_at = docker_time(self.clock())

    def add_image(self, repository: str, tag: str, image_id: str | None = None) -> ImageInfo:
        """Simulate a locally present Docker image (read-only inventory input)."""
        image = ImageInfo(
            image_id=image_id or ("img-" + uuid.uuid4().hex[:16]),
            repository=repository,
            tag=tag,
            created_at="2026-12-29 00:00:00 +0000 UTC",
        )
        self.images.append(image)
        return image

    def add_foreign(self, name: str, image_ref: str = "foreign-image:v9") -> FakeContainer:
        """Simulate a manually created container occupying the managed identity."""
        container = FakeContainer(
            container_id="foreign" + uuid.uuid4().hex[:15] + "0" * 42,
            name=name,
            image_ref=image_ref,
            labels={},
            state="running",
            started_at=docker_time(self.clock()),
        )
        self.by_name[name] = container
        self.by_id[container.container_id] = container
        return container


class FakeDelivery:
    def __init__(self, offset: int):
        self.topic = "test"
        self.partition = 0
        self.offset = offset


class FakePublisher:
    """In-memory publisher double recording and validating every publication."""

    def __init__(self, bus: list[dict[str, Any]]):
        self.bus = bus
        self.published: list[dict[str, Any]] = []
        self.contract = Contract.load()

    def publish(self, event: dict[str, Any]) -> FakeDelivery:
        issues = validate_event(event, contract=self.contract)
        if issues:
            raise AssertionError(
                f"fake publisher received invalid event: {[(i.code, i.message[:100]) for i in issues]}"
            )
        self.published.append(event)
        self.bus.append(event)
        return FakeDelivery(len(self.bus))

    def close(self) -> None:
        pass

    def of_type(self, event_type: str) -> list[dict[str, Any]]:
        return [event for event in self.published if event.get("type") == event_type]


class ProvisionerHarness:
    """One provisioner wired to in-memory bus, docker, and clock doubles."""

    def __init__(self, *, max_restart_attempts: int = 3, stable_run_seconds: float = 3600.0):
        self.bus: list[dict[str, Any]] = []
        self.clock = FakeClock()
        self.docker = FakeDockerClient(self.clock)
        self.publisher = FakePublisher(self.bus)
        self.registry = AssetRegistry.load()
        self.config = ProvisionerConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("fake:9092",),
            max_restart_attempts=max_restart_attempts,
            backoff_base_seconds=1.0,
            stable_run_seconds=stable_run_seconds,
        )
        self.provisioner = Provisioner(
            self.config,
            registry=self.registry,
            docker_client=self.docker,
            publisher=self.publisher,
            replay_scanner=lambda: list(self.bus),
            now=self.clock,
        )

    def handle(self, event: dict[str, Any]) -> str:
        self.bus.append(event)
        return self.provisioner.handle_event(event)

    def scan(self) -> list[dict[str, Any]]:
        return self.provisioner.reconcile("scan")

    def declared_and_running(self, actor_type: str = "reactor") -> dict[str, Any]:
        """Convenience: declare, process, and scan until healthy."""
        decl = declaration(actor_type)
        outcome = self.handle(decl)
        assert outcome == "accepted", outcome
        self.scan()
        return decl


# ---------------------------------------------------------------------------
# Asset registry
# ---------------------------------------------------------------------------


class AssetRegistryTest(unittest.TestCase):
    def test_repository_registry_loads_and_contains_reactor(self):
        registry = AssetRegistry.load()
        self.assertIn("reactor", registry.identities())
        asset = registry.get("reactor")
        self.assertIsNotNone(asset)
        self.assertEqual("permanent", asset.lifecycle_class)
        self.assertEqual("ai-factory-reactor", asset.image_name)
        self.assertEqual(("topic", "bootstrap_servers"), asset.required_config)
        self.assertEqual(
            {
                "topic": "AI_FACTORY_REACTOR_TOPIC",
                "bootstrap_servers": "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS",
                "concurrency_policy_file": "AI_FACTORY_REACTOR_CONCURRENCY_POLICY_FILE",
            },
            asset.config_env_mapping,
        )

    def test_registry_rejects_missing_artifact(self):
        with self.assertRaises(ProvisionerError):
            AssetRegistry.load(path="/nonexistent/assets.json")

    def test_registry_rejects_invalid_document(self):
        import json

        with self.assertRaises(ProvisionerError):
            AssetRegistry.load(path=Path(__file__).parent / "no-such-registry.json")
        # a malformed JSON artifact fails loudly
        bad = Path("/tmp/bad-assets.json")
        bad.write_text("{not json", encoding="utf-8")
        try:
            with self.assertRaises(ProvisionerError):
                AssetRegistry.load(path=bad)
        finally:
            bad.unlink()


# ---------------------------------------------------------------------------
# Declaration validation
# ---------------------------------------------------------------------------


class ImagePinningTest(unittest.TestCase):
    def test_digest_pinned(self):
        pinned, detail = image_ref_is_pinned("ai-factory-reactor@sha256:" + "a" * 64)
        self.assertTrue(pinned)

    def test_tag_pinned(self):
        pinned, _ = image_ref_is_pinned("ai-factory-reactor:v1.0.0")
        self.assertTrue(pinned)

    def test_latest_tag_rejected(self):
        pinned, detail = image_ref_is_pinned("ai-factory-reactor:latest")
        self.assertFalse(pinned)
        self.assertIn("floating", detail)

    def test_no_tag_rejected(self):
        pinned, detail = image_ref_is_pinned("ai-factory-reactor")
        self.assertFalse(pinned)


class DeclarationEvaluationTest(unittest.TestCase):
    def setUp(self):
        self.registry = AssetRegistry.load()

    def test_valid_declaration_accepted(self):
        result = evaluate_declaration(declaration(), self.registry)
        self.assertTrue(result.accepted)

    def test_unknown_asset_rejected(self):
        result = evaluate_declaration(declaration(actor_type="nonexistent-actor"), self.registry)
        self.assertFalse(result.accepted)
        self.assertEqual("unknown-asset", result.rejection_reason)
        self.assertIn("unknown-asset", result.issues[0])

    def test_missing_config_key_rejected(self):
        result = evaluate_declaration(
            declaration(config={"topic": "ai-factory.events.v1"}), self.registry
        )
        self.assertFalse(result.accepted)
        self.assertEqual("invalid-config", result.rejection_reason)
        self.assertTrue(any("missing-config-keys" in issue for issue in result.issues))

    def test_extra_config_key_rejected(self):
        result = evaluate_declaration(
            declaration(config={**REACTOR_CONFIG, "surprise": "x"}), self.registry
        )
        self.assertFalse(result.accepted)
        self.assertTrue(any("unexpected-config-keys" in issue for issue in result.issues))

    def test_floating_tag_rejected(self):
        result = evaluate_declaration(declaration(image_ref="ai-factory-reactor:latest"), self.registry)
        self.assertFalse(result.accepted)
        self.assertTrue(any("unpinned-image" in issue for issue in result.issues))

    def test_wrong_image_repository_rejected(self):
        result = evaluate_declaration(declaration(image_ref="some-other-image:v1"), self.registry)
        self.assertFalse(result.accepted)
        self.assertTrue(any("image-asset-mismatch" in issue for issue in result.issues))

    def test_registry_qualified_image_accepted(self):
        result = evaluate_declaration(
            declaration(image_ref="registry.example.com/ai-factory-reactor:v2"), self.registry
        )
        self.assertTrue(result.accepted)


# ---------------------------------------------------------------------------
# Desired-state projection
# ---------------------------------------------------------------------------


class DesiredStateProjectionTest(unittest.TestCase):
    def test_accepted_declaration_is_desired(self):
        decl = declaration()
        bus = [decl]
        harness = ProvisionerHarness()
        harness.provisioner.observe(decl)
        acceptance = harness.provisioner._construct_declaration_accepted(
            decl, evaluate_declaration(decl, harness.registry)
        )
        bus.append(acceptance)
        desired = build_desired_state(bus)
        self.assertIn("reactor", desired)
        self.assertEqual(REACTOR_IMAGE, desired["reactor"].image_ref)

    def test_retraction_removes_desired(self):
        decl = declaration()
        harness = ProvisionerHarness()
        harness.provisioner.observe(decl)
        acceptance = harness.provisioner._construct_declaration_accepted(
            decl, evaluate_declaration(decl, harness.registry)
        )
        bus = [decl, acceptance, retraction()]
        desired = build_desired_state(bus)
        self.assertNotIn("reactor", desired)

    def test_redeclaration_latest_wins(self):
        harness = ProvisionerHarness()
        decl1 = declaration(image_ref="ai-factory-reactor:v1")
        decl2 = declaration(image_ref="ai-factory-reactor:v2")
        acc1 = harness.provisioner._construct_declaration_accepted(
            decl1, evaluate_declaration(decl1, harness.registry)
        )
        acc2 = harness.provisioner._construct_declaration_accepted(
            decl2, evaluate_declaration(decl2, harness.registry)
        )
        bus = [decl1, acc1, decl2, acc2]
        desired = build_desired_state(bus)
        self.assertEqual("ai-factory-reactor:v2", desired["reactor"].image_ref)

    def test_rejected_declaration_never_enters_desired_state(self):
        decl = declaration(actor_type="nonexistent-actor")
        harness = ProvisionerHarness()
        harness.provisioner.observe(decl)
        rejection = harness.provisioner._construct_declaration_rejected(
            decl, evaluate_declaration(decl, harness.registry)
        )
        bus = [decl, rejection]
        desired = build_desired_state(bus)
        self.assertNotIn("nonexistent-actor", desired)
        # The actor type is still bus-visible (known) for inventory purposes,
        # but it is not desired state.
        self.assertIn("nonexistent-actor", known_actor_types(bus))


# ---------------------------------------------------------------------------
# Contract validation of the new event types
# ---------------------------------------------------------------------------


class NewEventContractTest(unittest.TestCase):
    def test_valid_declaration_passes_contract(self):
        issues = validate_event(declaration(), contract=Contract.load())
        self.assertEqual([], [i.code for i in issues])

    def test_valid_retraction_passes_contract(self):
        issues = validate_event(retraction(), contract=Contract.load())
        self.assertEqual([], [i.code for i in issues])


# ---------------------------------------------------------------------------
# Reconciliation lifecycle (done-criteria behaviors)
# ---------------------------------------------------------------------------


class DeclarationLifecycleTest(unittest.TestCase):
    def test_declare_results_in_exactly_one_running_container_with_causal_facts(self):
        harness = ProvisionerHarness()
        decl = declaration()
        outcome = harness.handle(decl)

        self.assertEqual("accepted", outcome)
        # Exactly one container created, running, with managed labels.
        self.assertEqual(1, len(harness.docker.by_name))
        container = harness.docker.by_name[managed_container_name("reactor")]
        self.assertEqual("running", container.state)
        self.assertEqual(REACTOR_IMAGE, container.image_ref)
        self.assertEqual("true", container.labels[MANAGED_LABEL])
        self.assertEqual("reactor", container.labels["ai-factory.actor-type"])

        # Config injected through the asset contract env mapping.
        self.assertEqual(
            {
                "AI_FACTORY_REACTOR_TOPIC": "ai-factory.events.v1",
                "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
            },
            harness.docker.create_calls[0]["environment"],
        )

        # Causal order on the bus: declaration → acceptance → reconcile_started
        # → created → started → reconcile_completed.
        acceptance = harness.publisher.of_type(PROVISIONER_DECLARATION_ACCEPTED)
        self.assertEqual(1, len(acceptance))
        self.assertEqual(decl["id"], acceptance[0]["causationid"])
        self.assertEqual(decl["id"], acceptance[0]["correlationid"])

        created = harness.publisher.of_type(PROVISIONER_INSTANCE_CREATED)
        started = harness.publisher.of_type(PROVISIONER_INSTANCE_STARTED)
        self.assertEqual(1, len(created))
        self.assertEqual(1, len(started))
        reconcile_started = harness.publisher.of_type(PROVISIONER_RECONCILE_STARTED)
        self.assertEqual(1, len(reconcile_started))
        self.assertEqual(decl["id"], reconcile_started[0]["causationid"])
        self.assertEqual(reconcile_started[0]["id"], created[0]["causationid"])
        self.assertEqual(reconcile_started[0]["id"], started[0]["causationid"])
        self.assertEqual(0, started[0]["data"]["restart_attempt"])

    def test_scan_observes_healthy_exactly_once(self):
        harness = ProvisionerHarness()
        harness.declared_and_running()
        harness.scan()
        healthy = harness.publisher.of_type(PROVISIONER_INSTANCE_HEALTHY)
        self.assertEqual(1, len(healthy))
        # Further scans do not re-announce health.
        harness.scan()
        harness.scan()
        self.assertEqual(1, len(harness.publisher.of_type(PROVISIONER_INSTANCE_HEALTHY)))

    def test_invalid_declaration_rejected_loudly_no_docker_mutation(self):
        harness = ProvisionerHarness()
        bad = declaration(actor_type="nonexistent-actor")
        outcome = harness.handle(bad)
        self.assertEqual("rejected", outcome)
        rejections = harness.publisher.of_type(PROVISIONER_DECLARATION_REJECTED)
        self.assertEqual(1, len(rejections))
        self.assertEqual("unknown-asset", rejections[0]["data"]["rejection_reason"])
        self.assertEqual(bad["id"], rejections[0]["causationid"])
        # No Docker mutation, no reconcile for a rejected declaration.
        self.assertEqual([], harness.docker.create_calls)
        self.assertEqual([], harness.publisher.of_type(PROVISIONER_RECONCILE_STARTED))
        self.assertNotIn("nonexistent-actor", build_desired_state(list(harness.bus)))

    def test_bad_config_declaration_rejected(self):
        harness = ProvisionerHarness()
        bad = declaration(config={"topic": "ai-factory.events.v1"})
        outcome = harness.handle(bad)
        self.assertEqual("rejected", outcome)
        rejection = harness.publisher.of_type(PROVISIONER_DECLARATION_REJECTED)[0]
        self.assertEqual("invalid-config", rejection["data"]["rejection_reason"])
        self.assertEqual([], harness.docker.create_calls)

    def test_declaration_deduplicated_on_replay(self):
        harness = ProvisionerHarness()
        decl = declaration()
        harness.handle(decl)
        acceptance_count = len(harness.publisher.of_type(PROVISIONER_DECLARATION_ACCEPTED))
        created_count = len(harness.docker.by_name)
        # Re-delivery of the same declaration: scan-before-publish reconciliation.
        outcome = harness.provisioner.process_declaration(decl)
        self.assertEqual("deduplicated", outcome)
        self.assertEqual(
            acceptance_count, len(harness.publisher.of_type(PROVISIONER_DECLARATION_ACCEPTED))
        )
        self.assertEqual(created_count, len(harness.docker.by_name))


class RestartSupervisionTest(unittest.TestCase):
    def test_killed_container_restarted_bounded_then_degraded(self):
        harness = ProvisionerHarness(max_restart_attempts=2)
        harness.declared_and_running()
        container_name = managed_container_name("reactor")

        # First death: bounded restart attempt 1.
        harness.docker.kill(container_name)
        harness.clock.advance(10)
        harness.scan()
        restarts = [
            e for e in harness.publisher.of_type(PROVISIONER_INSTANCE_STARTED)
            if e["data"]["restart_attempt"] >= 1
        ]
        self.assertEqual(1, len(restarts))
        self.assertEqual(1, restarts[0]["data"]["restart_attempt"])
        self.assertEqual("running", harness.docker.by_name[container_name].state)

        # Second death: attempt 2 (the configured maximum).
        harness.docker.kill(container_name)
        harness.clock.advance(60)
        harness.scan()
        restarts = [
            e for e in harness.publisher.of_type(PROVISIONER_INSTANCE_STARTED)
            if e["data"]["restart_attempt"] >= 1
        ]
        self.assertEqual(2, len(restarts))

        # Third death: attempts exhausted → visible degradation, no restart.
        harness.docker.kill(container_name)
        harness.clock.advance(600)
        harness.scan()
        degraded = harness.publisher.of_type(PROVISIONER_INSTANCE_DEGRADED)
        self.assertEqual(1, len(degraded))
        self.assertIn("restart attempts exhausted", degraded[0]["data"]["detail"])
        self.assertEqual(2, degraded[0]["data"]["restart_count"])
        # Container left exited; no further start calls.
        self.assertEqual("exited", harness.docker.by_name[container_name].state)
        start_count_after_degradation = len(harness.docker.start_calls)

        # Repeated scans do not spam degraded facts or restart.
        harness.clock.advance(600)
        harness.scan()
        harness.scan()
        self.assertEqual(1, len(harness.publisher.of_type(PROVISIONER_INSTANCE_DEGRADED)))
        self.assertEqual(start_count_after_degradation, len(harness.docker.start_calls))

    def test_backoff_delay_before_first_restart(self):
        harness = ProvisionerHarness()
        harness.provisioner.config = ProvisionerConfig(
            topic=harness.provisioner.config.topic,
            bootstrap_servers=harness.provisioner.config.bootstrap_servers,
            max_restart_attempts=5,
            backoff_base_seconds=30.0,
        )
        harness.declared_and_running()
        container_name = managed_container_name("reactor")
        harness.docker.kill(container_name)
        harness.clock.advance(1)
        harness.scan()
        # Backoff not elapsed: no restart yet.
        self.assertEqual(
            0, len([e for e in harness.publisher.of_type(PROVISIONER_INSTANCE_STARTED) if e["data"]["restart_attempt"] >= 1])
        )
        harness.clock.advance(60)
        harness.scan()
        self.assertEqual(
            1, len([e for e in harness.publisher.of_type(PROVISIONER_INSTANCE_STARTED) if e["data"]["restart_attempt"] >= 1])
        )

    def test_stable_run_resets_restart_budget(self):
        harness = ProvisionerHarness(max_restart_attempts=2, stable_run_seconds=100.0)
        harness.declared_and_running()
        container_name = managed_container_name("reactor")
        harness.docker.kill(container_name)
        harness.clock.advance(10)
        harness.scan()
        self.assertEqual(1, derive_restart_attempts(list(harness.bus), "reactor"))

        # Container now runs stably well past stable_run_seconds.
        harness.clock.advance(1000)
        harness.scan()
        # Budget reset is visible in the next healthy fact's restart_count.
        healthy = harness.publisher.of_type(PROVISIONER_INSTANCE_HEALTHY)
        self.assertEqual(0, healthy[-1]["data"]["restart_count"])


class RetractionTest(unittest.TestCase):
    def test_retract_stops_and_removes_managed_container(self):
        harness = ProvisionerHarness()
        harness.declared_and_running()
        container_name = managed_container_name("reactor")
        self.assertIn(container_name, harness.docker.by_name)

        retract = retraction()
        harness.handle(retract)

        self.assertNotIn(container_name, harness.docker.by_name)
        stopped = harness.publisher.of_type(PROVISIONER_INSTANCE_STOPPED)
        removed = harness.publisher.of_type(PROVISIONER_INSTANCE_REMOVED)
        self.assertEqual(1, len(stopped))
        self.assertEqual(1, len(removed))
        self.assertEqual(retract["id"], stopped[0]["correlationid"])

        # Retraction is idempotent: repeated reconciles mutate nothing.
        harness.scan()
        self.assertEqual(1, len(harness.publisher.of_type(PROVISIONER_INSTANCE_REMOVED)))
        self.assertEqual([], harness.docker.stop_calls[1:] if harness.docker.stop_calls else [])

    def test_retract_with_no_container_is_noop(self):
        harness = ProvisionerHarness()
        harness.handle(retraction())
        self.assertEqual([], harness.docker.create_calls)
        self.assertEqual([], harness.docker.remove_calls)

    def test_scan_triggered_cleanup_facts_are_caused_by_the_retraction(self):
        """Scan reconciles race the consumer-delivered retraction reconcile.

        When the consumer lags behind (it replays history from earliest on a
        fresh group), the 1-second scan observes the retraction first and
        performs the cleanup. The stopped/removed lifecycle facts must still
        root causally in the retraction fact — never in the incidental scan
        reconcile — because the retraction is the true cause of the removal
        and downstream causal evidence correlates with the retraction event.
        """
        harness = ProvisionerHarness()
        harness.declared_and_running()
        container_name = managed_container_name("reactor")
        self.assertIn(container_name, harness.docker.by_name)

        retract = retraction()
        # The retraction is on the bus but the consumer has not processed it:
        # the scan-triggered reconcile observes it first through replay.
        harness.bus.append(retract)
        harness.scan()

        self.assertNotIn(container_name, harness.docker.by_name)
        stopped = harness.publisher.of_type(PROVISIONER_INSTANCE_STOPPED)
        removed = harness.publisher.of_type(PROVISIONER_INSTANCE_REMOVED)
        self.assertEqual(1, len(stopped))
        self.assertEqual(1, len(removed))
        self.assertEqual(retract["id"], stopped[0]["correlationid"])
        self.assertEqual(retract["id"], stopped[0]["causationid"])
        self.assertEqual(retract["id"], removed[0]["correlationid"])
        self.assertEqual(retract["id"], removed[0]["causationid"])

    def test_retraction_triggered_cleanup_facts_cause_directly_in_retraction(self):
        harness = ProvisionerHarness()
        harness.declared_and_running()
        retract = retraction()
        harness.handle(retract)

        stopped = harness.publisher.of_type(PROVISIONER_INSTANCE_STOPPED)
        removed = harness.publisher.of_type(PROVISIONER_INSTANCE_REMOVED)
        self.assertEqual(1, len(stopped))
        self.assertEqual(1, len(removed))
        # Causal chain is direct: the retraction fact causes the removal
        # lifecycle facts, with no dependence on which reconcile ran.
        self.assertEqual(retract["id"], removed[0]["correlationid"])
        self.assertEqual(retract["id"], removed[0]["causationid"])

    def test_latest_retraction_wins_causation_across_redeclarations(self):
        """After redeclare/retract cycles, cleanup attributes to the newest retraction."""
        harness = ProvisionerHarness()
        harness.declared_and_running()
        first_retract = retraction()
        harness.handle(first_retract)
        # Redeclare and retract again: the second retraction is the live cause.
        decl2 = declaration()
        self.assertEqual("accepted", harness.handle(decl2))
        container_name = managed_container_name("reactor")
        self.assertIn(container_name, harness.docker.by_name)
        second_retract = retraction()
        harness.bus.append(second_retract)
        harness.scan()

        removed = harness.publisher.of_type(PROVISIONER_INSTANCE_REMOVED)
        self.assertEqual(2, len(removed))
        self.assertEqual(first_retract["id"], removed[0]["correlationid"])
        self.assertEqual(second_retract["id"], removed[1]["correlationid"])
        self.assertEqual(second_retract["id"], removed[1]["causationid"])


class ForeignContainerSafetyTest(unittest.TestCase):
    def test_foreign_container_blocks_without_mutation(self):
        harness = ProvisionerHarness()
        container_name = managed_container_name("reactor")
        foreign = harness.docker.add_foreign(container_name)

        decl = declaration()
        outcome = harness.handle(decl)
        self.assertEqual("accepted", outcome)

        blocked = harness.publisher.of_type(PROVISIONER_INSTANCE_BLOCKED)
        self.assertEqual(1, len(blocked))
        self.assertIn("unmanaged container", blocked[0]["data"]["detail"])
        self.assertEqual(foreign.container_id, blocked[0]["data"]["container_id"])

        # Zero mutations against the foreign container; no managed creation.
        self.assertEqual([], harness.docker.create_calls)
        self.assertEqual([], harness.docker.stop_calls)
        self.assertEqual([], harness.docker.remove_calls)
        self.assertIn(container_name, harness.docker.by_name)
        self.assertEqual("running", harness.docker.by_name[container_name].state)

        # Repeated scans re-report nothing new.
        harness.scan()
        self.assertEqual(1, len(harness.publisher.of_type(PROVISIONER_INSTANCE_BLOCKED)))

        # When the foreign container disappears, convergence proceeds.
        del harness.docker.by_name[foreign.name]
        del harness.docker.by_id[foreign.container_id]
        harness.scan()
        self.assertEqual(1, len(harness.docker.by_name))
        managed = harness.docker.by_name[container_name]
        self.assertEqual("true", managed.labels[MANAGED_LABEL])
        self.assertEqual(REACTOR_IMAGE, managed.image_ref)

    def test_foreign_container_never_removed_by_retraction(self):
        harness = ProvisionerHarness()
        container_name = managed_container_name("reactor")
        foreign = harness.docker.add_foreign(container_name)
        harness.handle(retraction())
        # The foreign container is untouched.
        self.assertIn(container_name, harness.docker.by_name)
        self.assertEqual(foreign.container_id, harness.docker.by_name[container_name].container_id)

    def test_cross_scope_managed_container_is_foreign_not_adopted(self):
        """A managed container belonging to a different topic scope is blocked,
        never adopted or mutated: exactly one instance runs per topic scope."""
        harness = ProvisionerHarness()
        container_name = managed_container_name("reactor")
        cross_scope = FakeContainer(
            container_id="crossscope" + uuid.uuid4().hex[:13] + "0" * 44,
            name=container_name,
            image_ref=REACTOR_IMAGE,
            labels={
                MANAGED_LABEL: "true",
                "ai-factory.managed-by": "provisioner",
                "ai-factory.actor-type": "reactor",
                "ai-factory.image-ref": REACTOR_IMAGE,
                "ai-factory.topic": "ai-factory.events.v1",  # different scope
            },
            state="running",
            started_at=docker_time(harness.clock()),
        )
        harness.docker.by_name[container_name] = cross_scope
        harness.docker.by_id[cross_scope.container_id] = cross_scope

        harness.handle(declaration())
        blocked = harness.publisher.of_type(PROVISIONER_INSTANCE_BLOCKED)
        self.assertEqual(1, len(blocked))
        self.assertIn("belongs to topic scope", blocked[0]["data"]["detail"])
        # Zero mutations: the cross-scope container is untouched.
        self.assertEqual([], harness.docker.create_calls)
        self.assertEqual([], harness.docker.stop_calls)
        self.assertEqual([], harness.docker.remove_calls)
        self.assertEqual("running", harness.docker.by_name[container_name].state)
        self.assertEqual(cross_scope.container_id, harness.docker.by_name[container_name].container_id)

        # Retraction also never touches the cross-scope container.
        harness.handle(retraction())
        self.assertEqual(cross_scope.container_id, harness.docker.by_name[container_name].container_id)
        self.assertEqual([], harness.docker.remove_calls)


class UpgradeByRedeclarationTest(unittest.TestCase):
    def test_redeclaration_with_new_version_replaces_container(self):
        harness = ProvisionerHarness()
        harness.declared_and_running()
        container_name = managed_container_name("reactor")
        old_container_id = harness.docker.by_name[container_name].container_id

        new_image = "ai-factory-reactor:v2.0.0"
        decl2 = declaration(image_ref=new_image)
        outcome = harness.handle(decl2)
        self.assertEqual("accepted", outcome)

        # Old container stopped, removed, new container created and started.
        stopped = harness.publisher.of_type(PROVISIONER_INSTANCE_STOPPED)
        removed = harness.publisher.of_type(PROVISIONER_INSTANCE_REMOVED)
        created = harness.publisher.of_type(PROVISIONER_INSTANCE_CREATED)
        self.assertEqual(1, len(stopped))
        self.assertEqual(1, len(removed))
        self.assertEqual(2, len(created))
        self.assertEqual(old_container_id, removed[0]["data"]["container_id"])
        self.assertNotEqual(old_container_id, harness.docker.by_name[container_name].container_id)
        self.assertEqual(new_image, harness.docker.by_name[container_name].image_ref)
        self.assertEqual("running", harness.docker.by_name[container_name].state)


class UnstartableActorTest(unittest.TestCase):
    def test_missing_image_surfaces_as_degraded_fact_not_crash(self):
        harness = ProvisionerHarness()
        # The image reference satisfies the asset contract (correct
        # repository, pinned tag) but the image does not exist locally, so
        # docker create fails at reconciliation time.
        decl = declaration(image_ref="ai-factory-reactor:missing")
        outcome = harness.handle(decl)
        self.assertEqual("accepted", outcome)
        degraded = harness.publisher.of_type(PROVISIONER_INSTANCE_DEGRADED)
        self.assertEqual(1, len(degraded))
        self.assertIn("reconciliation failed", degraded[0]["data"]["detail"])

        # Repeated scans keep it visible without spamming.
        harness.scan()
        self.assertEqual(1, len(harness.publisher.of_type(PROVISIONER_INSTANCE_DEGRADED)))


# ---------------------------------------------------------------------------
# Restart / crash idempotence (done-criteria behavior 4 and 9)
# ---------------------------------------------------------------------------


class RestartIdempotenceTest(unittest.TestCase):
    def test_provisioner_restart_reconstructs_state_without_duplication(self):
        harness = ProvisionerHarness()
        decl = harness.declared_and_running()
        container_name = managed_container_name("reactor")
        first_container_id = harness.docker.by_name[container_name].container_id
        created_count = len(harness.docker.create_calls)
        started_count = len(harness.docker.start_calls)
        healthy_count = len(harness.publisher.of_type(PROVISIONER_INSTANCE_HEALTHY))

        # Simulate a full provisioner restart: brand new instance, no memory
        # beyond the bus, same Docker reality.
        harness2 = ProvisionerHarness()
        harness2.bus = harness.bus
        harness2.docker = harness.docker
        harness2.clock = harness.clock
        harness2.provisioner = Provisioner(
            harness.config,
            registry=harness2.registry,
            docker_client=harness.docker,
            publisher=FakePublisher(harness.bus),
            replay_scanner=lambda: list(harness.bus),
            now=harness.clock,
        )
        harness2.provisioner.reconcile_bus()
        harness2.scan()

        # No duplicate container, no repeated mutations, no new facts for
        # the already-healthy instance.
        self.assertEqual(1, len(harness.docker.by_name))
        self.assertEqual(first_container_id, harness.docker.by_name[container_name].container_id)
        self.assertEqual(created_count, len(harness.docker.create_calls))
        self.assertEqual(started_count, len(harness.docker.start_calls))
        new_healthy = [
            e for e in harness2.publisher.of_type(PROVISIONER_INSTANCE_HEALTHY)
        ]
        self.assertEqual(0, len(new_healthy))

    def test_replayed_declaration_not_reprocessed(self):
        harness = ProvisionerHarness()
        decl = harness.declared_and_running()
        acceptance_count = len(
            [e for e in harness.bus if e.get("type") == PROVISIONER_DECLARATION_ACCEPTED]
        )
        created_count = len(harness.docker.create_calls)

        # Fresh provisioner replays the bus and processes the same declaration.
        fresh = Provisioner(
            harness.config,
            registry=harness.registry,
            docker_client=harness.docker,
            publisher=FakePublisher(harness.bus),
            replay_scanner=lambda: list(harness.bus),
            now=harness.clock,
        )
        fresh.reconcile_bus()
        outcome = fresh.process_declaration(decl)
        self.assertEqual("deduplicated", outcome)
        self.assertEqual(acceptance_count, len(
            [e for e in harness.bus if e.get("type") == PROVISIONER_DECLARATION_ACCEPTED]
        ))
        self.assertEqual(created_count, len(harness.docker.create_calls))


# ---------------------------------------------------------------------------
# Operator inventory
# ---------------------------------------------------------------------------


class OperatorInventoryTest(unittest.TestCase):
    def test_inventory_shows_desired_live_unmanaged_and_reconciliations(self):
        harness = ProvisionerHarness()
        harness.declared_and_running()
        harness.docker.add_foreign("ai-factory-job-ephemeral-123")

        inventory = operator_inventory(
            list(harness.bus), harness.docker, harness.registry, topic="ai-factory.smoke.v1"
        )

        desired_types = [row["actor_type"] for row in inventory["desired_actors"]]
        self.assertIn("reactor", desired_types)
        self.assertTrue(
            next(row for row in inventory["desired_actors"] if row["actor_type"] == "reactor")[
                "asset_registered"
            ]
        )

        managed = {row["actor_type"]: row for row in inventory["managed_instances"]}
        self.assertIn("reactor", managed)
        self.assertEqual("healthy", managed["reactor"]["bus_state"])
        self.assertEqual("running", managed["reactor"]["live_docker_state"])

        self.assertEqual([], inventory["unmatched_desired"])

        unmanaged_names = [row["name"] for row in inventory["unmanaged_factory_containers"]]
        self.assertIn("ai-factory-job-ephemeral-123", unmanaged_names)

        self.assertGreaterEqual(len(inventory["recent_reconciliations"]), 1)

    def test_inventory_lists_unmanaged_factory_images(self):
        harness = ProvisionerHarness()
        harness.declared_and_running()
        # Factory-relevant images: an ephemeral job actor image and a
        # superseded actor version. Plus noise that must not be listed.
        harness.docker.add_image("ai-factory-echo-fixture-actor", "local")
        superseded = harness.docker.add_image("ai-factory-reactor", "v0.9.0")
        desired_image = harness.docker.add_image(REACTOR_IMAGE.split(":")[0], REACTOR_IMAGE.split(":")[1])
        harness.docker.add_image("ubuntu", "24.04")
        harness.docker.add_image("postgres", "<none>")

        inventory = operator_inventory(
            list(harness.bus), harness.docker, harness.registry, topic="ai-factory.smoke.v1"
        )

        image_refs = [row["image_ref"] for row in inventory["unmanaged_factory_images"]]
        self.assertIn("ai-factory-echo-fixture-actor:local", image_refs)
        self.assertIn("ai-factory-reactor:v0.9.0", image_refs)
        # The pinned image of the currently desired actor is visible through
        # the managed-instance rows, not duplicated as an unmanaged image.
        self.assertNotIn("ai-factory-reactor:v1.0.0", image_refs)
        # Non-factory images are never listed.
        self.assertNotIn("ubuntu:24.04", image_refs)
        self.assertNotIn("postgres", image_refs)

        superseded_row = next(
            row for row in inventory["unmanaged_factory_images"] if row["image_ref"] == "ai-factory-reactor:v0.9.0"
        )
        self.assertEqual(superseded.image_id, superseded_row["image_id"])
        self.assertEqual(superseded.created_at, superseded_row["created_at"])
        self.assertNotIn(
            desired_image.image_id, [row["image_id"] for row in inventory["unmanaged_factory_images"]]
        )

    def test_inventory_marks_unmatched_desired_when_blocked(self):
        harness = ProvisionerHarness()
        harness.docker.add_foreign(managed_container_name("reactor"))
        harness.handle(declaration())
        inventory = operator_inventory(
            list(harness.bus), harness.docker, harness.registry, topic="ai-factory.smoke.v1"
        )
        unmatched = [row["actor_type"] for row in inventory["unmatched_desired"]]
        self.assertIn("reactor", unmatched)


class DockerSubstrateHelperTest(unittest.TestCase):
    def test_missing_object_stderr_detected_regardless_of_cli_casing(self):
        # Real-world CLI casings seen across Docker versions.
        self.assertTrue(docker_stderr_reports_missing("error: no such object: ai-factory-actor-reactor"))
        self.assertTrue(docker_stderr_reports_missing("Error: No such object: ai-factory-actor-reactor"))
        self.assertTrue(
            docker_stderr_reports_missing(
                "Error response from daemon: No such container: ai-factory-actor-reactor"
            )
        )

    def test_genuine_failures_are_not_treated_as_absence(self):
        self.assertFalse(docker_stderr_reports_missing("Cannot connect to the Docker daemon at unix:///var/run/docker.sock"))
        self.assertFalse(docker_stderr_reports_missing("permission denied while trying to connect"))
        self.assertFalse(docker_stderr_reports_missing(""))


class SubprocessDockerClientTest(unittest.TestCase):
    """Offline argv/parsing evidence for the real CLI substrate.

    ``subprocess.run`` is replaced with a deterministic double (the same
    technique the publish-plumbing tests use for the Kafka client), so the
    substrate's command construction, missing-object detection, and JSON
    parsing are exercised without a Docker daemon and without network access.
    """

    def patch_docker_cli(self, handler: Any) -> None:
        def fake_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            assert argv[0] == "docker", f"substrate must call the docker CLI, got {argv[0]!r}"
            return handler(argv[1:])

        patcher = mock.patch(
            "ai_factory_runtime.provisioner.subprocess.run", side_effect=fake_run
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def cli_result(
        argv: list[str], *, stdout: str = "", stderr: str = "", returncode: int = 0
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["docker", *argv], returncode, stdout, stderr)

    def test_inspect_reports_absent_container_for_lowercase_missing_object(self):
        # The exact casing the real-Docker harness encountered: lowercase
        # "error: no such object:". Absence must be a None observation, not a
        # control-plane failure.
        self.patch_docker_cli(
            lambda argv: self.cli_result(
                argv, stderr="error: no such object: ai-factory-actor-reactor", returncode=1
            )
        )
        self.assertIsNone(SubprocessDockerClient().inspect("ai-factory-actor-reactor"))

    def test_inspect_reports_absent_container_for_uppercase_missing_object(self):
        self.patch_docker_cli(
            lambda argv: self.cli_result(
                argv, stderr="Error: No such object: ai-factory-actor-reactor", returncode=1
            )
        )
        self.assertIsNone(SubprocessDockerClient().inspect("ai-factory-actor-reactor"))

    def test_inspect_raises_loudly_on_genuine_daemon_failure(self):
        self.patch_docker_cli(
            lambda argv: self.cli_result(
                argv,
                stderr="Cannot connect to the Docker daemon at unix:///var/run/docker.sock",
                returncode=1,
            )
        )
        with self.assertRaises(ProvisionerError):
            SubprocessDockerClient().inspect("ai-factory-actor-reactor")

    def test_inspect_parses_container_json(self):
        inspected = {
            "Id": "abc123",
            "Name": "/ai-factory-actor-reactor",
            "State": {"Status": "running", "StartedAt": "2026-12-29T20:00:00.000000000Z"},
            "Config": {
                "Image": "ai-factory-reactor:v1.0.0",
                "Labels": {"ai-factory.managed": "true", "ai-factory.topic": "ai-factory.smoke.v1"},
            },
        }

        def handler(argv: list[str]) -> subprocess.CompletedProcess[str]:
            self.assertEqual(["inspect", "ai-factory-actor-reactor"], argv)
            return self.cli_result(argv, stdout=json.dumps([inspected]) + "\n")

        self.patch_docker_cli(handler)
        info = SubprocessDockerClient().inspect("ai-factory-actor-reactor")
        self.assertIsNotNone(info)
        self.assertEqual("abc123", info.container_id)
        self.assertEqual("ai-factory-actor-reactor", info.name)
        self.assertEqual("running", info.state)
        self.assertEqual("ai-factory-reactor:v1.0.0", info.image_ref)
        self.assertEqual("true", info.labels["ai-factory.managed"])

    def test_list_images_parses_image_ls_json(self):
        rows = [
            {
                "ID": "img1",
                "Repository": "ai-factory-reactor",
                "Tag": "v1.0.0",
                "CreatedAt": "2026-12-29 00:00:00 +0000 UTC",
            },
            {
                "ID": "img2",
                "Repository": "ai-factory-echo-fixture-actor",
                "Tag": "local",
                "CreatedAt": "2026-12-28 00:00:00 +0000 UTC",
            },
            {"ID": "img3", "Repository": "ubuntu", "Tag": "24.04", "CreatedAt": "2026-01-01 00:00:00 +0000 UTC"},
        ]

        def handler(argv: list[str]) -> subprocess.CompletedProcess[str]:
            self.assertEqual(["image", "ls", "--format", "{{json .}}"], argv)
            return self.cli_result(argv, stdout="".join(json.dumps(row) + "\n" for row in rows))

        self.patch_docker_cli(handler)
        images = SubprocessDockerClient().list_images()
        refs = [image.image_ref for image in images]
        self.assertIn("ai-factory-reactor:v1.0.0", refs)
        self.assertIn("ai-factory-echo-fixture-actor:local", refs)
        self.assertIn("ubuntu:24.04", refs)
        reactor = next(image for image in images if image.image_ref == "ai-factory-reactor:v1.0.0")
        self.assertEqual("img1", reactor.image_id)
        self.assertEqual("2026-12-29 00:00:00 +0000 UTC", reactor.created_at)

    def test_list_images_raises_loudly_on_daemon_failure(self):
        self.patch_docker_cli(
            lambda argv: self.cli_result(
                argv, stderr="Cannot connect to the Docker daemon", returncode=1
            )
        )
        with self.assertRaises(ProvisionerError):
            SubprocessDockerClient().list_images()



# ---------------------------------------------------------------------------
# Contractual extra_hosts (MP-30 continuation)
# ---------------------------------------------------------------------------


class ExtraHostsContractTest(unittest.TestCase):
    """Offline evidence for the contractual extra_hosts declaration key.

    The key is optional and additive: declarations carrying it are accepted,
    malformed entries are rejected loudly at the contract boundary, and the
    entries pass through verbatim into the docker create invocation. Absence
    of the key produces no declaration-sourced add-host flags.
    """

    def test_declaration_with_extra_hosts_accepted_end_to_end(self):
        harness = ProvisionerHarness()
        decl = declaration(extra_hosts=["lenovo.local:host-gateway"])
        outcome = harness.handle(decl)

        self.assertEqual("accepted", outcome)
        # The acceptance fact echoes the pinned mapping verbatim.
        acceptance = harness.publisher.of_type(PROVISIONER_DECLARATION_ACCEPTED)
        self.assertEqual(1, len(acceptance))
        self.assertEqual(["lenovo.local:host-gateway"], acceptance[0]["data"]["extra_hosts"])

        # Pass-through: the docker create invocation carries the mapping.
        self.assertEqual(1, len(harness.docker.create_calls))
        self.assertEqual(
            ("lenovo.local:host-gateway",),
            harness.docker.create_calls[0]["extra_hosts"],
        )

    def test_declaration_without_extra_hosts_produces_no_pass_through(self):
        harness = ProvisionerHarness()
        decl = declaration()
        outcome = harness.handle(decl)

        self.assertEqual("accepted", outcome)
        acceptance = harness.publisher.of_type(PROVISIONER_DECLARATION_ACCEPTED)
        self.assertEqual(1, len(acceptance))
        self.assertNotIn("extra_hosts", acceptance[0]["data"])
        self.assertEqual((), harness.docker.create_calls[0]["extra_hosts"])

    def test_declaration_with_extra_hosts_passes_event_contract(self):
        issues = validate_event(
            declaration(extra_hosts=["lenovo.local:host-gateway"]), contract=Contract.load()
        )
        self.assertEqual([], [i.code for i in issues])

    def test_malformed_extra_hosts_entry_rejected_by_contract(self):
        # "lenovo.local" carries no colon-separated host part: the strict
        # jsonschema pattern rejects the declaration before it ever reaches
        # the Provisioner.
        issues = validate_event(
            declaration(extra_hosts=["lenovo.local"]), contract=Contract.load()
        )
        self.assertNotEqual([], [i.code for i in issues])

    def test_extra_hosts_not_array_rejected_by_contract(self):
        decl = declaration()
        decl["data"]["extra_hosts"] = "lenovo.local:host-gateway"
        issues = validate_event(decl, contract=Contract.load())
        self.assertNotEqual([], [i.code for i in issues])

    def test_desired_state_projection_carries_extra_hosts(self):
        harness = ProvisionerHarness()
        decl = declaration(extra_hosts=["lenovo.local:host-gateway", "broker.internal:10.0.0.2"])
        harness.provisioner.observe(decl)
        acceptance = harness.provisioner._construct_declaration_accepted(
            decl, evaluate_declaration(decl, harness.registry)
        )
        desired = build_desired_state([decl, acceptance])
        self.assertEqual(
            ("lenovo.local:host-gateway", "broker.internal:10.0.0.2"),
            desired["reactor"].extra_hosts,
        )

    def test_docker_create_cli_carries_add_host_flags_in_order(self):
        captured: list[list[str]] = []

        patcher = mock.patch(
            "ai_factory_runtime.provisioner.subprocess.run",
            side_effect=lambda argv, **kw: (
                captured.append(list(argv[1:])),
                subprocess.CompletedProcess(argv, 0, "abc123\n", ""),
            )[1],
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        client = SubprocessDockerClient()
        client.create_container(
            name="ai-factory-actor-reactor",
            image_ref="ai-factory-reactor:v1.0.0",
            labels={"ai-factory.managed": "true"},
            environment={},
            memory_mb=None,
            cpu_shares=None,
            extra_hosts=["lenovo.local:host-gateway"],
        )
        argv = captured[0]
        self.assertEqual("create", argv[0])
        flags = [argv[i + 1] for i, token in enumerate(argv) if token == "--add-host"]
        # The baseline host-gateway mapping comes first (pre-existing
        # substrate behavior); declared extra_hosts follow verbatim.
        self.assertEqual(
            ["host.docker.internal:host-gateway", "lenovo.local:host-gateway"], flags
        )

    def test_docker_create_cli_without_extra_hosts_carries_no_declared_flags(self):
        captured: list[list[str]] = []

        patcher = mock.patch(
            "ai_factory_runtime.provisioner.subprocess.run",
            side_effect=lambda argv, **kw: (
                captured.append(list(argv[1:])),
                subprocess.CompletedProcess(argv, 0, "abc123\n", ""),
            )[1],
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        client = SubprocessDockerClient()
        client.create_container(
            name="ai-factory-actor-reactor",
            image_ref="ai-factory-reactor:v1.0.0",
            labels={},
            environment={},
            memory_mb=None,
            cpu_shares=None,
        )
        flags = [argv for argv in captured[0] if argv == "lenovo.local:host-gateway"]
        self.assertEqual([], flags)
        add_hosts = [
            captured[0][i + 1] for i, token in enumerate(captured[0]) if token == "--add-host"
        ]
        # Only the baseline mapping; absence of the key adds nothing.
        self.assertEqual(["host.docker.internal:host-gateway"], add_hosts)


if __name__ == "__main__":
    unittest.main()
