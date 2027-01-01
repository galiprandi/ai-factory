"""Deterministic desired-state Provisioner for permanent factory actors.

The Provisioner is persistent mechanical infrastructure — a reconciler, not
an agent. The architect declares desired permanent actors through additive bus
events; the Provisioner reconciles that desired state against Docker reality:
creating, starting, supervising, and removing managed containers, and
publishing instance lifecycle facts back to the bus. It contains no LLM, no
stochastic judgment, and no rescue heroics beyond bounded restart plus visible
degradation.

Four internal concepts are deliberately separated:

- the repository-versioned asset registry entries (``contracts/assets/``);
- the bus-declared desired topology (latest-accepted-declaration-wins);
- the bus-derived instance lifecycle history;
- live Docker reality.

Each reconciliation pass compares desired against actual and emits the minimal
corrective mutation set plus the corresponding bus facts. Kafka remains
historical truth for both declarations and lifecycle; local state is a
rebuildable cache.

MP-30 invariants:

- exactly one Provisioner instance may run against a given topic —
  scan-then-act is not atomic across independent processes;
- managed containers are mechanically distinguishable through labels and a
  deterministic name, so foreign-container safety is enforceable;
- containers the Provisioner did not create are never adopted, mutated,
  stopped, or removed — a conflicting unmanaged container produces a visible
  ``instance_blocked`` fact and zero mutations;
- image references in declarations must be pinned; no floating tags are
  desired truth;
- the Provisioner injects no credentials into managed actors; configuration
  values are non-secret operational parameters only, injected exclusively
  through the asset contract's environment mapping;
- restarts are bounded: after ``max_restart_attempts`` crash restarts of one
  container incarnation the actor surfaces as a visible ``instance_degraded``
  fact, never as an infinite tight restart loop or silent eternal failure.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ai_factory_events import Contract, EventPublisher, construct_event, validate_event
from ai_factory_events.consumption import replay_events
from ai_factory_events.errors import EventPublishError, EventValidationError
from ai_factory_events.publishing import FACTORY_EVENTS_TOPIC, SMOKE_TOPIC

from confluent_kafka import Consumer, KafkaError, TopicPartition

# ---------------------------------------------------------------------------
# Event type constants (MP-30 additive contracts)
# ---------------------------------------------------------------------------

PROVISIONER_ACTOR_DECLARED = "ai_factory.provisioner.actor_declared.v1"
PROVISIONER_ACTOR_RETRACTED = "ai_factory.provisioner.actor_retracted.v1"
PROVISIONER_DECLARATION_ACCEPTED = "ai_factory.provisioner.declaration_accepted.v1"
PROVISIONER_DECLARATION_REJECTED = "ai_factory.provisioner.declaration_rejected.v1"
PROVISIONER_RECONCILE_STARTED = "ai_factory.provisioner.reconcile_started.v1"
PROVISIONER_RECONCILE_COMPLETED = "ai_factory.provisioner.reconcile_completed.v1"
PROVISIONER_INSTANCE_CREATED = "ai_factory.provisioner.instance_created.v1"
PROVISIONER_INSTANCE_STARTED = "ai_factory.provisioner.instance_started.v1"
PROVISIONER_INSTANCE_HEALTHY = "ai_factory.provisioner.instance_healthy.v1"
PROVISIONER_INSTANCE_DEGRADED = "ai_factory.provisioner.instance_degraded.v1"
PROVISIONER_INSTANCE_STOPPED = "ai_factory.provisioner.instance_stopped.v1"
PROVISIONER_INSTANCE_REMOVED = "ai_factory.provisioner.instance_removed.v1"
PROVISIONER_INSTANCE_BLOCKED = "ai_factory.provisioner.instance_blocked.v1"

INSTANCE_FACT_TYPES = frozenset(
    {
        PROVISIONER_INSTANCE_CREATED,
        PROVISIONER_INSTANCE_STARTED,
        PROVISIONER_INSTANCE_HEALTHY,
        PROVISIONER_INSTANCE_DEGRADED,
        PROVISIONER_INSTANCE_STOPPED,
        PROVISIONER_INSTANCE_REMOVED,
        PROVISIONER_INSTANCE_BLOCKED,
    }
)
PROVISIONER_FACT_TYPES = INSTANCE_FACT_TYPES | frozenset(
    {
        PROVISIONER_DECLARATION_ACCEPTED,
        PROVISIONER_DECLARATION_REJECTED,
        PROVISIONER_RECONCILE_STARTED,
        PROVISIONER_RECONCILE_COMPLETED,
    }
)
DECLARATION_INPUT_TYPES = frozenset({PROVISIONER_ACTOR_DECLARED, PROVISIONER_ACTOR_RETRACTED})

ALLOWED_PROVISIONER_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC})

PROVISIONER_SOURCE = "urn:ai-factory:producer:provisioner"
PROVISIONER_ACTOR = "urn:ai-factory:actor:provisioner"

# ---------------------------------------------------------------------------
# Managed-container mechanical identity
# ---------------------------------------------------------------------------

#: Label marking containers the Provisioner created and therefore owns.
#: Foreign containers without this label are never adopted or mutated.
MANAGED_LABEL = "ai-factory.managed"
ACTOR_TYPE_LABEL = "ai-factory.actor-type"
IMAGE_REF_LABEL = "ai-factory.image-ref"
TOPIC_LABEL = "ai-factory.topic"
MANAGED_BY_LABEL = "ai-factory.managed-by"

#: Deterministic managed container name pattern. Docker name uniqueness is
#: the mechanical basis of the exactly-one-instance-per-actor invariant.
MANAGED_NAME_PREFIX = "ai-factory-actor-"

#: Name-prefix identifying factory-relevant containers for the read-only
#: unmanaged inventory scan (dispatcher job containers, ad-hoc tooling).
FACTORY_NAME_PREFIX = "ai-factory-"

ACTOR_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")


def managed_container_name(actor_type: str) -> str:
    """Deterministic managed container name for one actor type."""
    return MANAGED_NAME_PREFIX + actor_type


def managed_container_labels(actor_type: str, image_ref: str, topic: str) -> dict[str, str]:
    """Mechanical managed-container labels making ownership unambiguous."""
    return {
        MANAGED_LABEL: "true",
        MANAGED_BY_LABEL: "provisioner",
        ACTOR_TYPE_LABEL: actor_type,
        IMAGE_REF_LABEL: image_ref,
        TOPIC_LABEL: topic,
    }


class ProvisionerError(RuntimeError):
    """Visible Provisioner failure. Operation fails closed rather than pretending health."""


class AssetRegistryError(ProvisionerError):
    """The repository asset contract artifact is missing, malformed, or invalid."""


# ---------------------------------------------------------------------------
# Asset registry
# ---------------------------------------------------------------------------


def default_asset_registry_path() -> Path:
    return Path(__file__).resolve().parent.parent / "contracts" / "assets" / "assets.v1.json"


@dataclass(frozen=True)
class Asset:
    """One repository-registered asset definition conforming to the v1 contract."""

    identity: str
    description: str
    image_name: str
    dockerfile: str
    event_types_consumed: tuple[str, ...]
    event_types_emitted: tuple[str, ...]
    required_config: tuple[str, ...]
    config_env_mapping: dict[str, str]
    memory_mb: int
    cpu_shares: int | None
    lifecycle_class: str


@dataclass(frozen=True)
class AssetRegistry:
    """Loaded, validated asset registry keyed by asset identity."""

    assets: dict[str, Asset]

    def get(self, identity: str) -> Asset | None:
        return self.assets.get(identity)

    def identities(self) -> list[str]:
        return sorted(self.assets)

    @classmethod
    def load(cls, path: str | Path | None = None) -> AssetRegistry:
        """Load and strictly validate the repository asset definitions.

        Raises ``AssetRegistryError`` with a machine-readable message when the
        artifact is missing, malformed, or violates the asset contract schema.
        Validation uses the repository's pinned jsonschema dependency; no
        network access is involved.
        """
        from jsonschema import Draft202012Validator

        registry_path = Path(path) if path is not None else default_asset_registry_path()
        schema_path = registry_path.parent / "asset-contract.v1.schema.json"
        try:
            document = json.loads(registry_path.read_text(encoding="utf-8"))
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except OSError as error:
            raise AssetRegistryError(f"cannot read asset contract artifacts: {error}") from error
        except json.JSONDecodeError as error:
            raise AssetRegistryError(
                f"asset contract artifact {registry_path} is not valid JSON: {error}"
            ) from error

        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))
        if errors:
            detail = "; ".join(
                f"{list(error.absolute_path)}: {error.message}" for error in errors[:5]
            )
            raise AssetRegistryError(f"asset contract violation: {detail}")

        assets: dict[str, Asset] = {}
        for entry in document["assets"]:
            asset = Asset(
                identity=entry["identity"],
                description=entry["description"],
                image_name=entry["image"]["name"],
                dockerfile=entry["image"]["dockerfile"],
                event_types_consumed=tuple(entry["event_types_consumed"]),
                event_types_emitted=tuple(entry["event_types_emitted"]),
                required_config=tuple(entry["required_config"]),
                config_env_mapping=dict(entry["config_env_mapping"]),
                memory_mb=int(entry["resource_needs"]["memory_mb"]),
                cpu_shares=(
                    int(entry["resource_needs"]["cpu_shares"])
                    if "cpu_shares" in entry["resource_needs"]
                    else None
                ),
                lifecycle_class=entry["lifecycle_class"],
            )
            if asset.identity in assets:
                raise AssetRegistryError(f"duplicate asset identity {asset.identity!r}")
            missing_env = [
                key for key in asset.required_config if key not in asset.config_env_mapping
            ]
            if missing_env:
                raise AssetRegistryError(
                    f"asset {asset.identity!r} config_env_mapping misses required keys: "
                    + ", ".join(sorted(missing_env))
                )
            assets[asset.identity] = asset
        if not assets:
            raise AssetRegistryError("asset registry declares no assets")
        return cls(assets=assets)


# ---------------------------------------------------------------------------
# Declaration validation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DeclarationEvaluation:
    """Validation outcome for one desired-actor declaration."""

    accepted: bool
    rejection_reason: str | None
    detail: str | None
    issues: tuple[str, ...] = ()


def image_repo_of(image_ref: str) -> str:
    """Repository part of an image reference (tag and digest stripped)."""
    if "@sha256:" in image_ref:
        return image_ref.split("@sha256:", 1)[0]
    last_colon = image_ref.rfind(":")
    if last_colon > 0 and "/" not in image_ref[last_colon:]:
        return image_ref[:last_colon]
    return image_ref


def image_ref_is_pinned(image_ref: str) -> tuple[bool, str]:
    """A declaration image reference must be pinned, never a floating tag."""
    if "@sha256:" in image_ref:
        digest = image_ref.split("@sha256:", 1)[1]
        if re.fullmatch(r"[0-9a-f]{64}", digest):
            return True, "digest-pinned"
        return False, "malformed sha256 digest"
    last_colon = image_ref.rfind(":")
    if last_colon > 0 and "/" not in image_ref[last_colon:]:
        tag = image_ref[last_colon + 1 :]
        if tag == "latest":
            return False, "floating tag 'latest' is not desired truth"
        return True, f"tag-pinned:{tag}"
    return False, "no explicit tag (defaults to floating 'latest')"


def image_ref_matches_asset(image_ref: str, asset: Asset) -> bool:
    """The declaration's image repository must be the asset's declared image."""
    repo = image_repo_of(image_ref)
    return repo == asset.image_name or repo.endswith("/" + asset.image_name)


def evaluate_declaration(
    declaration: dict[str, Any],
    registry: AssetRegistry,
) -> DeclarationEvaluation:
    """Evaluate one contract-valid declaration against the repository asset contract.

    The event contract already guarantees payload shape (``actor_type``,
    ``image_ref``, non-empty string ``config`` values). This boundary performs
    the asset-contract judgments: unknown asset, configuration keys, image
    pinning, and image/asset consistency. Rejected declarations never enter
    the desired state and are published as loud ``declaration_rejected`` bus
    facts, never silently ignored.
    """
    payload = declaration.get("data") if isinstance(declaration.get("data"), dict) else {}
    actor_type = str(payload.get("actor_type") or "")
    image_ref = str(payload.get("image_ref") or "")
    config = payload.get("config") if isinstance(payload.get("config"), dict) else {}

    asset = registry.get(actor_type)
    if asset is None:
        known = ", ".join(registry.identities()) or "(none)"
        return DeclarationEvaluation(
            accepted=False,
            rejection_reason="unknown-asset",
            detail=f"declaration references actor_type {actor_type!r} not registered in the repository asset registry; registered assets: {known}",
            issues=(f"unknown-asset:{actor_type}",),
        )

    issues: list[str] = []
    config_keys = set(config)
    required = set(asset.required_config)
    missing = sorted(required - config_keys)
    extra = sorted(config_keys - required)
    if missing:
        issues.append("missing-config-keys:" + ",".join(missing))
    if extra:
        issues.append("unexpected-config-keys:" + ",".join(extra))

    pinned, pin_detail = image_ref_is_pinned(image_ref)
    if not pinned:
        issues.append(f"unpinned-image:{pin_detail}")

    if not image_ref_matches_asset(image_ref, asset):
        issues.append(
            f"image-asset-mismatch:{image_repo_of(image_ref)}!={asset.image_name}"
        )

    if issues:
        return DeclarationEvaluation(
            accepted=False,
            rejection_reason="contract-violation" if not (missing or extra) else "invalid-config",
            detail="declaration violates the asset contract for "
            f"{actor_type!r}: " + "; ".join(issues),
            issues=tuple(issues),
        )

    return DeclarationEvaluation(
        accepted=True,
        rejection_reason=None,
        detail=None,
        issues=(),
    )


# ---------------------------------------------------------------------------
# Desired-state projection (bus-derived, rebuildable)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DesiredActor:
    """One bus-visible desired permanent actor (latest accepted declaration)."""

    actor_type: str
    image_ref: str
    config: dict[str, str]
    declaration_event_id: str
    declared_at: str
    extra_hosts: tuple[str, ...] = ()


def _payload_of(document: dict[str, Any]) -> dict[str, Any]:
    data = document.get("data")
    return data if isinstance(data, dict) else {}


def build_desired_state(
    documents: list[dict[str, Any]],
) -> dict[str, DesiredActor]:
    """Rebuild the desired-topology projection from ordered bus facts.

    Declaration events are immutable facts; the desired state is the
    replay-derived latest-declaration-wins projection. Only declarations the
    Provisioner accepted enter the desired state; retraction is a fact that
    makes the actor not desired. Rejected or pending declarations never
    change the projection.
    """
    accepted_declaration_ids: set[str] = set()
    for document in documents:
        if not isinstance(document, dict) or document.get("type") != PROVISIONER_DECLARATION_ACCEPTED:
            continue
        declaration_id = _payload_of(document).get("declaration_id")
        if isinstance(declaration_id, str):
            accepted_declaration_ids.add(str(uuid.UUID(declaration_id)))

    desired: dict[str, DesiredActor] = {}
    for document in documents:
        if not isinstance(document, dict):
            continue
        event_type = document.get("type")
        payload = _payload_of(document)
        actor_type = payload.get("actor_type")
        if not isinstance(actor_type, str):
            continue
        if event_type == PROVISIONER_ACTOR_DECLARED:
            event_id = document.get("id")
            if not isinstance(event_id, str):
                continue
            try:
                normalized = str(uuid.UUID(event_id))
            except (ValueError, TypeError, AttributeError):
                continue
            if normalized not in accepted_declaration_ids:
                continue
            config = payload.get("config")
            if not isinstance(config, dict):
                continue
            hosts = payload.get("extra_hosts")
            extra_hosts = (
                tuple(str(entry) for entry in hosts)
                if isinstance(hosts, list)
                else ()
            )
            desired[actor_type] = DesiredActor(
                actor_type=actor_type,
                image_ref=str(payload.get("image_ref") or ""),
                config={str(k): str(v) for k, v in config.items()},
                declaration_event_id=str(event_id),
                declared_at=str(document.get("time") or ""),
                extra_hosts=extra_hosts,
            )
        elif event_type == PROVISIONER_ACTOR_RETRACTED:
            desired.pop(actor_type, None)
    return desired


def known_actor_types(documents: list[dict[str, Any]]) -> set[str]:
    """Every actor type visible in provisioner-domain bus facts.

    The reconciliation sweep inspects these names so managed containers of
    retracted actors are found and cleaned up even when the Provisioner was
    down while the retraction was processed live.
    """
    types: set[str] = set()
    for document in documents:
        if not isinstance(document, dict) or document.get("type") not in (
            PROVISIONER_ACTOR_DECLARED,
            PROVISIONER_ACTOR_RETRACTED,
            *PROVISIONER_FACT_TYPES,
        ):
            continue
        actor_type = _payload_of(document).get("actor_type")
        if isinstance(actor_type, str):
            types.add(actor_type)
    return types


@dataclass(frozen=True)
class LastInstanceFact:
    """The most recent instance lifecycle fact for one actor, bus-derived."""

    fact_type: str
    container_id: str
    event_id: str
    time: str


def derive_last_instance_fact(
    documents: list[dict[str, Any]],
    actor_type: str,
) -> LastInstanceFact | None:
    """Bus-derived last instance lifecycle fact for one actor type."""
    last: LastInstanceFact | None = None
    for document in documents:
        if not isinstance(document, dict) or document.get("type") not in INSTANCE_FACT_TYPES:
            continue
        payload = _payload_of(document)
        if payload.get("actor_type") != actor_type:
            continue
        last = LastInstanceFact(
            fact_type=str(document.get("type")),
            container_id=str(payload.get("container_id") or ""),
            event_id=str(document.get("id")),
            time=str(document.get("time") or ""),
        )
    return last


def derive_restart_attempts(
    documents: list[dict[str, Any]],
    actor_type: str,
) -> int:
    """Bounded-restart attempt count for the current container incarnation.

    A container incarnation begins at ``instance_created``; every subsequent
    ``instance_started`` fact carries the restart attempt number, so the last
    one is the authoritative count. A new incarnation resets the budget.
    """
    attempts = 0
    for document in documents:
        if not isinstance(document, dict):
            continue
        payload = _payload_of(document)
        if payload.get("actor_type") != actor_type:
            continue
        if document.get("type") == PROVISIONER_INSTANCE_CREATED:
            attempts = 0
        elif document.get("type") == PROVISIONER_INSTANCE_STARTED:
            try:
                attempts = max(attempts, int(payload.get("restart_attempt", 0)))
            except (TypeError, ValueError):
                continue
    return attempts


# ---------------------------------------------------------------------------
# Docker substrate
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ContainerInfo:
    """One Docker container as the Provisioner sees it."""

    container_id: str
    name: str
    image_ref: str
    state: str
    labels: dict[str, str]
    started_at: str | None = None
    finished_at: str | None = None


@dataclass(frozen=True)
class ImageInfo:
    """One Docker image as the read-only operator inventory sees it.

    Images are never mutated by the Provisioner; they appear only in the
    read-only unmanaged-component scan. ``image_ref`` reconstructs the
    reference form operators use (``repository:tag``), degrading to the bare
    repository for dangling/untagged rows.
    """

    image_id: str
    repository: str
    tag: str
    created_at: str | None = None

    @property
    def image_ref(self) -> str:
        if self.tag and self.tag != "<none>":
            return f"{self.repository}:{self.tag}"
        return self.repository


def docker_stderr_reports_missing(stderr: str) -> bool:
    """True when Docker CLI stderr says the referenced object does not exist.

    Docker CLI message casing is not stable across versions (``Error: No such
    object:`` vs ``error: no such object:``), so the check is
    case-insensitive. Absence is a normal reconciler observation, never a
    control-plane failure.
    """
    lowered = stderr.lower()
    return (
        "no such object" in lowered
        or "no such container" in lowered
        or "no such image" in lowered
    )


def _parse_docker_time(value: Any) -> float | None:
    """Parse Docker's RFC3339-with-nanoseconds timestamps to unix seconds."""
    if not isinstance(value, str) or not value:
        return None
    from datetime import datetime, timezone

    text = value.split(".")[0]
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


class DockerClient(Protocol):
    """Narrow Docker substrate the Provisioner depends on.

    The concrete implementation shells out to the ``docker`` CLI exactly like
    the pre-existing dispatcher runtime; tests substitute in-memory doubles.
    ``list_images`` is read-only inventory surface only: the Provisioner never
    builds, pulls, tags, or removes images.
    """

    def check_available(self) -> None: ...
    def inspect(self, identifier: str) -> ContainerInfo | None: ...
    def create_container(
        self,
        *,
        name: str,
        image_ref: str,
        labels: Mapping[str, str],
        environment: Mapping[str, str],
        memory_mb: int | None,
        cpu_shares: int | None,
        extra_hosts: Iterable[str] = (),
    ) -> str: ...
    def start_container(self, container_id: str) -> None: ...
    def stop_container(self, container_id: str, timeout_seconds: int) -> None: ...
    def remove_container(self, container_id: str, *, force: bool) -> None: ...
    def list_containers(self) -> list[ContainerInfo]: ...
    def list_images(self) -> list[ImageInfo]: ...


class SubprocessDockerClient:
    """Docker CLI substrate matching the repository's existing runtime pattern."""

    def __init__(self, timeout_seconds: float = 60.0):
        self.timeout_seconds = timeout_seconds

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["docker", *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ProvisionerError(
                f"docker command {args[0]} failed: {type(error).__name__}: {error}"
            ) from error

    def check_available(self) -> None:
        result = self._run(["version", "--format", "{{.Server.Version}}"])
        if result.returncode != 0:
            raise ProvisionerError(
                "docker is unavailable or the current user cannot access the daemon: "
                f"{result.stderr.strip() or 'no server reachable'}"
            )

    def inspect(self, identifier: str) -> ContainerInfo | None:
        result = self._run(["inspect", identifier])
        if result.returncode != 0:
            stderr = result.stderr.strip()
            if docker_stderr_reports_missing(stderr):
                # Docker CLI casing for "object not found" varies across
                # versions ("Error: No such object: …" vs
                # "error: no such object: …"); absence is absence either way.
                return None
            raise ProvisionerError(f"docker inspect {identifier!r} failed: {stderr}")
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ProvisionerError(
                f"docker inspect {identifier!r} returned malformed JSON: {error}"
            ) from error
        if not isinstance(data, list) or not data:
            return None
        return self._parse_inspect(data[0])

    @staticmethod
    def _parse_inspect(data: dict[str, Any]) -> ContainerInfo:
        state = data.get("State", {}) if isinstance(data.get("State"), dict) else {}
        config = data.get("Config", {}) if isinstance(data.get("Config"), dict) else {}
        labels = config.get("Labels") or {}
        return ContainerInfo(
            container_id=str(data.get("Id", "")),
            name=str(data.get("Name", "")).lstrip("/"),
            image_ref=str(config.get("Image") or ""),
            state=str(state.get("Status") or data.get("State", {}).get("State") or ""),
            labels={str(k): str(v) for k, v in labels.items()},
            started_at=state.get("StartedAt"),
            finished_at=state.get("FinishedAt"),
        )

    def create_container(
        self,
        *,
        name: str,
        image_ref: str,
        labels: Mapping[str, str],
        environment: Mapping[str, str],
        memory_mb: int | None,
        cpu_shares: int | None,
        extra_hosts: Iterable[str] = (),
    ) -> str:
        args = ["create", "--name", name, "--add-host", "host.docker.internal:host-gateway"]
        # Contractual extra_hosts entries are passed through verbatim as
        # --add-host flags. They are declaration data, never provisioner
        # implementation constants: absence of the key produces no
        # declaration-sourced add-host flags here.
        for entry in extra_hosts:
            args += ["--add-host", entry]
        for key in sorted(labels):
            args += ["--label", f"{key}={labels[key]}"]
        for key in sorted(environment):
            args += ["-e", f"{key}={environment[key]}"]
        if memory_mb is not None:
            args += ["--memory", f"{memory_mb}m"]
        if cpu_shares is not None:
            args += ["--cpu-shares", str(cpu_shares)]
        args.append(image_ref)
        result = self._run(args)
        if result.returncode != 0:
            raise ProvisionerError(
                f"docker create for {name!r} (image {image_ref!r}) failed: {result.stderr.strip()}"
            )
        container_id = result.stdout.strip()
        if not container_id:
            raise ProvisionerError(f"docker create for {name!r} returned no container id")
        return container_id

    def start_container(self, container_id: str) -> None:
        result = self._run(["start", container_id])
        if result.returncode != 0:
            raise ProvisionerError(
                f"docker start {container_id!r} failed: {result.stderr.strip()}"
            )

    def stop_container(self, container_id: str, timeout_seconds: int) -> None:
        result = self._run(["stop", "-t", str(timeout_seconds), container_id])
        if result.returncode != 0:
            raise ProvisionerError(
                f"docker stop {container_id!r} failed: {result.stderr.strip()}"
            )

    def remove_container(self, container_id: str, *, force: bool) -> None:
        args = ["rm"]
        if force:
            args.append("-f")
        args.append(container_id)
        result = self._run(args)
        if result.returncode != 0:
            raise ProvisionerError(
                f"docker rm {container_id!r} failed: {result.stderr.strip()}"
            )

    def list_containers(self) -> list[ContainerInfo]:
        result = self._run(["ps", "-a", "--format", "{{json .}}"])
        if result.returncode != 0:
            raise ProvisionerError(f"docker ps failed: {result.stderr.strip()}")
        containers: list[ContainerInfo] = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            names = data.get("Names") or ""
            name = str(names).split(",")[0] if names else ""
            labels: dict[str, str] = {}
            raw_labels = data.get("Labels") or ""
            for pair in str(raw_labels).split(","):
                if "=" in pair:
                    key, _, value = pair.partition("=")
                    labels[key] = value
            containers.append(
                ContainerInfo(
                    container_id=str(data.get("ID") or ""),
                    name=name,
                    image_ref=str(data.get("Image") or ""),
                    state=str(data.get("State") or ""),
                    labels=labels,
                )
            )
        return containers

    def list_images(self) -> list[ImageInfo]:
        """Read-only image listing for the operator inventory scan.

        ``docker image ls`` does not expose image labels, so factory-relevant
        images are discovered by repository-name prefix in the inventory
        (the same ``ai-factory-`` prefix that identifies factory-relevant
        containers); no image is ever mutated.
        """
        result = self._run(["image", "ls", "--format", "{{json .}}"])
        if result.returncode != 0:
            raise ProvisionerError(f"docker image ls failed: {result.stderr.strip()}")
        images: list[ImageInfo] = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            created_at = str(data.get("CreatedAt") or "")
            images.append(
                ImageInfo(
                    image_id=str(data.get("ID") or ""),
                    repository=str(data.get("Repository") or ""),
                    tag=str(data.get("Tag") or ""),
                    created_at=created_at or None,
                )
            )
        return images


# ---------------------------------------------------------------------------
# Provisioner service
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProvisionerConfig:
    topic: str = FACTORY_EVENTS_TOPIC
    bootstrap_servers: tuple[str, ...] = ()
    group_id: str = "ai-factory-provisioner"
    poll_seconds: float = 0.5
    reconcile_seconds: float = 10.0
    max_restart_attempts: int = 5
    backoff_base_seconds: float = 2.0
    stable_run_seconds: float = 300.0
    stop_timeout_seconds: int = 10


@dataclass
class _ActorRuntime:
    """Provisioner-local rebuildable bookkeeping for one actor type."""

    restart_attempts: int = 0
    announced: LastInstanceFact | None = None


class Provisioner:
    """Persistent deterministic desired-state reconciler for permanent actors.

    The bus is the only durable truth. The in-memory projection (documents
    cache plus per-actor runtime bookkeeping) is a rebuildable cache
    continuously reconstructed from consumed facts and from the service's own
    acknowledged publications. Before any publication decision the service
    reconciles by replaying bus reality so restarts and replay cannot
    duplicate acceptance facts or already-announced lifecycle observations.

    Because scan-then-act is not atomic across independent processes, exactly
    one Provisioner instance may run against a given topic.
    """

    def __init__(
        self,
        config: ProvisionerConfig,
        *,
        registry: AssetRegistry | None = None,
        docker_client: DockerClient | None = None,
        publisher: Any | None = None,
        replay_scanner: Callable[[], Iterable[Any]] | None = None,
        consumer: Any | None = None,
        output: Any | None = None,
        now: Callable[[], float] = time.time,
    ):
        if config.topic not in ALLOWED_PROVISIONER_TOPICS:
            raise ProvisionerError(
                f"provisioner topic {config.topic!r} is not approved; use {sorted(ALLOWED_PROVISIONER_TOPICS)}"
            )
        if not config.bootstrap_servers:
            raise ProvisionerError("provisioner requires explicit bootstrap servers")
        if config.max_restart_attempts < 1:
            raise ProvisionerError("max_restart_attempts must be at least 1")
        if config.backoff_base_seconds <= 0:
            raise ProvisionerError("backoff_base_seconds must be positive")
        self.config = config
        self.contract = Contract.load()
        self.registry = registry if registry is not None else AssetRegistry.load()
        self._docker = docker_client if docker_client is not None else SubprocessDockerClient()
        self._publisher = publisher
        self._replay_scanner = replay_scanner
        self._consumer = consumer
        self._output = output if output is not None else sys.stdout
        self._now = now
        self._documents: list[dict[str, Any]] = []
        self._runtime: dict[str, _ActorRuntime] = {}
        self._closed = False

    # -- logging -----------------------------------------------------------

    def log(self, event: str, **fields: Any) -> None:
        payload = {
            "time_unix": self._now(),
            "component": "provisioner",
            "event": event,
            **fields,
        }
        self._output.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")
        self._output.flush()

    # -- bus substrate -----------------------------------------------------

    def _create_consumer(self) -> Consumer:
        try:
            return Consumer(
                {
                    "bootstrap.servers": ",".join(self.config.bootstrap_servers),
                    "client.id": "ai-factory-provisioner",
                    "group.id": self.config.group_id,
                    "enable.auto.commit": False,
                    "enable.auto.offset.store": False,
                    "allow.auto.create.topics": False,
                    "auto.offset.reset": "earliest",
                    "enable.partition.eof": True,
                    "socket.timeout.ms": 5000,
                }
            )
        except Exception as error:
            raise ProvisionerError(
                f"cannot create provisioner Kafka consumer: {type(error).__name__}: {error}"
            ) from error

    @property
    def consumer(self) -> Any:
        if self._consumer is None:
            self._consumer = self._create_consumer()
            try:
                self._consumer.subscribe([self.config.topic])
            except Exception as error:
                raise ProvisionerError(
                    f"cannot subscribe provisioner consumer: {type(error).__name__}: {error}"
                ) from error
        return self._consumer

    @property
    def publisher(self) -> Any:
        if self._publisher is None:
            self._publisher = EventPublisher(topic=self.config.topic)
        return self._publisher

    def _scan_bus_documents(self) -> list[dict[str, Any]]:
        if self._replay_scanner is not None:
            scanned = list(self._replay_scanner())
        else:
            scanned = list(
                replay_events(
                    self.config.topic,
                    bootstrap_servers=self.config.bootstrap_servers,
                    timeout_seconds=10,
                    contract=self.contract,
                )
            )
        documents: list[dict[str, Any]] = []
        for item in scanned:
            document = getattr(item, "document", item)
            if isinstance(document, dict):
                documents.append(document)
        return documents

    def reconcile_bus(self) -> list[dict[str, Any]]:
        """Replace the disposable cache with a fresh bus-derived projection input."""
        self._documents = self._scan_bus_documents()
        return list(self._documents)

    def observe(self, event: dict[str, Any]) -> None:
        if isinstance(event, dict):
            self._documents.append(event)

    # -- state reconstruction ----------------------------------------------

    def desired_state(self) -> dict[str, DesiredActor]:
        return build_desired_state(self._documents)

    def _runtime_for(self, actor_type: str) -> _ActorRuntime:
        if actor_type not in self._runtime:
            self._runtime[actor_type] = _ActorRuntime(
                restart_attempts=derive_restart_attempts(self._documents, actor_type),
                announced=derive_last_instance_fact(self._documents, actor_type),
            )
        return self._runtime[actor_type]

    def _announce(self, actor_type: str, fact: dict[str, Any]) -> None:
        runtime = self._runtime_for(actor_type)
        payload = fact.get("data") if isinstance(fact.get("data"), dict) else {}
        runtime.announced = LastInstanceFact(
            fact_type=str(fact.get("type")),
            container_id=str(payload.get("container_id") or ""),
            event_id=str(fact.get("id")),
            time=str(fact.get("time") or ""),
        )

    # -- publication ---------------------------------------------------------

    def _publish_and_observe(self, event: dict[str, Any]) -> Any:
        issues = validate_event(event, contract=self.contract)
        if issues:
            raise EventValidationError(issues)
        metadata = self.publisher.publish(event)
        self.observe(event)
        if event.get("type") in INSTANCE_FACT_TYPES:
            self._announce(str(_payload_of(event).get("actor_type") or ""), event)
        return metadata

    # -- startup --------------------------------------------------------------

    def startup_validate(self) -> None:
        self._docker.check_available()
        consumer = self.consumer
        try:
            metadata = consumer.list_topics(topic=self.config.topic, timeout=5)
            topic_metadata = metadata.topics.get(self.config.topic)
        except Exception as error:
            raise ProvisionerError(
                f"broker metadata startup check failed closed for {self.config.topic}: "
                f"{type(error).__name__}: {error}"
            ) from error
        if topic_metadata is None or topic_metadata.error is not None:
            detail = "absent" if topic_metadata is None else str(topic_metadata.error)
            raise ProvisionerError(
                f"broker metadata startup check failed closed for {self.config.topic}: {detail}"
            )
        partition_ids = sorted(getattr(topic_metadata, "partitions", {}) or {})
        if partition_ids != [0]:
            raise ProvisionerError(
                f"broker metadata startup check failed closed for {self.config.topic}: "
                f"desired-state ordering requires exactly one partition [0], found {partition_ids}"
            )
        self.reconcile_bus()
        self.log(
            "startup-validated",
            topic=self.config.topic,
            group_id=self.config.group_id,
            documents=len(self._documents),
        )

    def commit_message(self, message: Any) -> None:
        try:
            self.consumer.commit(message=message, asynchronous=False)
        except TypeError:
            self.consumer.commit(message)
        except Exception as error:
            raise ProvisionerError(
                f"cannot commit provisioner consumer position: {type(error).__name__}: {error}"
            ) from error

    def _decode_valid_event(self, message: Any) -> dict[str, Any] | None:
        value = message.value()
        if value is None:
            self.log("message-ignored", reason="missing-value", offset=message.offset())
            return None
        try:
            document = json.loads(value.decode("utf-8"))
        except Exception as error:
            self.log(
                "message-ignored", reason="json-decode-error", error=str(error), offset=message.offset()
            )
            return None
        issues = validate_event(document, contract=self.contract)
        if issues:
            self.log(
                "message-ignored",
                reason="contract-invalid",
                failure_codes=[issue.code for issue in issues],
                offset=message.offset(),
            )
            return None
        return document

    # -- declaration processing ------------------------------------------------

    def _existing_decision_for(self, declaration_id: str) -> dict[str, Any] | None:
        normalized = str(uuid.UUID(declaration_id))
        for document in self._documents:
            if not isinstance(document, dict):
                continue
            if document.get("type") not in (
                PROVISIONER_DECLARATION_ACCEPTED,
                PROVISIONER_DECLARATION_REJECTED,
            ):
                continue
            payload = _payload_of(document)
            candidate = payload.get("declaration_id")
            if not isinstance(candidate, str):
                continue
            try:
                if str(uuid.UUID(candidate)) == normalized:
                    return document
            except (ValueError, TypeError, AttributeError):
                continue
        return None

    def process_declaration(self, declaration: dict[str, Any]) -> str:
        """Process one valid declaration fact with scan-before-publish reconciliation."""
        try:
            declaration_id = str(declaration["id"])
            str(uuid.UUID(declaration_id))
        except (ValueError, TypeError, AttributeError, KeyError):
            self.log("declaration-ignored", reason="malformed-declaration-id")
            return "ignored"

        self.reconcile_bus()
        if self._existing_decision_for(declaration_id) is not None:
            self.log("declaration-deduplicated", declaration_id=declaration_id)
            return "deduplicated"

        evaluation = evaluate_declaration(declaration, self.registry)
        payload = _payload_of(declaration)
        actor_type = str(payload.get("actor_type") or "")
        if evaluation.accepted:
            event = self._construct_declaration_accepted(declaration, evaluation)
            self._publish_and_observe(event)
            self.log(
                "declaration-accepted",
                declaration_id=declaration_id,
                actor_type=actor_type,
                image_ref=str(payload.get("image_ref") or ""),
            )
            return "accepted"

        event = self._construct_declaration_rejected(declaration, evaluation)
        self._publish_and_observe(event)
        self.log(
            "declaration-rejected",
            declaration_id=declaration_id,
            actor_type=actor_type,
            rejection_reason=evaluation.rejection_reason,
        )
        return "rejected"

    def _construct_declaration_accepted(
        self, declaration: dict[str, Any], evaluation: DeclarationEvaluation
    ) -> dict[str, Any]:
        payload = _payload_of(declaration)
        asset = self.registry.get(str(payload.get("actor_type") or ""))
        if asset is None:
            raise ProvisionerError("accepted declaration references an asset that vanished")
        return construct_event(
            type=PROVISIONER_DECLARATION_ACCEPTED,
            source=PROVISIONER_SOURCE,
            actor=PROVISIONER_ACTOR,
            caused_by=declaration,
            subject=f"provisioner-declaration/{declaration['id']}",
            data={
                "declaration_id": str(declaration["id"]),
                "actor_type": asset.identity,
                "image_ref": str(payload.get("image_ref") or ""),
                "config": {str(k): str(v) for k, v in (payload.get("config") or {}).items()},
                "lifecycle_class": asset.lifecycle_class,
                **(
                    {"extra_hosts": [str(entry) for entry in payload["extra_hosts"]]}
                    if isinstance(payload.get("extra_hosts"), list)
                    else {}
                ),
            },
        )

    def _construct_declaration_rejected(
        self, declaration: dict[str, Any], evaluation: DeclarationEvaluation
    ) -> dict[str, Any]:
        payload = _payload_of(declaration)
        return construct_event(
            type=PROVISIONER_DECLARATION_REJECTED,
            source=PROVISIONER_SOURCE,
            actor=PROVISIONER_ACTOR,
            caused_by=declaration,
            subject=f"provisioner-declaration/{declaration['id']}",
            data={
                "declaration_id": str(declaration["id"]),
                "actor_type": str(payload.get("actor_type") or ""),
                "rejection_reason": str(evaluation.rejection_reason),
                "detail": str(evaluation.detail),
                "issues": list(evaluation.issues),
            },
        )

    # -- reconciliation ---------------------------------------------------------

    def _construct_reconcile_started(
        self,
        trigger: str,
        trigger_event_ids: list[str],
        desired_types: list[str],
        cause: dict[str, Any] | None,
    ) -> dict[str, Any]:
        return construct_event(
            type=PROVISIONER_RECONCILE_STARTED,
            source=PROVISIONER_SOURCE,
            actor=PROVISIONER_ACTOR,
            caused_by=cause,
            subject=f"provisioner-reconcile/{trigger}",
            data={
                "trigger": trigger,
                "trigger_event_ids": trigger_event_ids,
                "desired_actor_types": desired_types,
            },
        )

    def _construct_reconcile_completed(
        self,
        trigger: str,
        trigger_event_ids: list[str],
        desired_types: list[str],
        actions: list[dict[str, Any]],
        cause: dict[str, Any],
    ) -> dict[str, Any]:
        return construct_event(
            type=PROVISIONER_RECONCILE_COMPLETED,
            source=PROVISIONER_SOURCE,
            actor=PROVISIONER_ACTOR,
            caused_by=cause,
            subject=f"provisioner-reconcile/{trigger}",
            data={
                "trigger": trigger,
                "trigger_event_ids": trigger_event_ids,
                "desired_actor_types": desired_types,
                "actions": actions,
            },
        )

    def _construct_instance_fact(
        self,
        fact_type: str,
        actor_type: str,
        container: ContainerInfo | None,
        image_ref: str,
        cause: dict[str, Any],
        *,
        detail: str | None = None,
        restart_attempt: int | None = None,
        restart_count: int | None = None,
        config: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "actor_type": actor_type,
            "container_id": container.container_id if container else "",
            "container_name": container.name if container else managed_container_name(actor_type),
            "image_ref": image_ref,
        }
        if detail is not None:
            data["detail"] = detail
        if restart_attempt is not None:
            data["restart_attempt"] = restart_attempt
        if restart_count is not None:
            data["restart_count"] = restart_count
        if config is not None:
            data["config"] = config
        return construct_event(
            type=fact_type,
            source=PROVISIONER_SOURCE,
            actor=PROVISIONER_ACTOR,
            caused_by=cause,
            subject=f"provisioner-instance/{actor_type}",
            data=data,
        )

    def reconcile(self, trigger: str, trigger_event: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """One deterministic reconciliation pass converging Docker reality to desired state."""
        self.reconcile_bus()
        desired = self.desired_state()
        desired_types = sorted(desired)
        trigger_event_ids = [str(trigger_event["id"])] if trigger_event else []

        started = self._construct_reconcile_started(trigger, trigger_event_ids, desired_types, trigger_event)
        self._publish_and_observe(started)

        actions: list[dict[str, Any]] = []
        for actor_type in desired_types:
            try:
                actions.extend(self._converge_desired_actor(actor_type, desired[actor_type], started))
            except ProvisionerError as error:
                # Unstartable actors surface as degraded visible facts; the
                # control plane never crashes on one actor's Docker failure.
                actions.append(self._announce_degraded_failure(actor_type, desired[actor_type], started, error))
        for actor_type in sorted(known_actor_types(self._documents) - set(desired_types)):
            try:
                actions.extend(self._cleanup_retracted_actor(actor_type, started))
            except ProvisionerError as error:
                self.log("cleanup-failed", actor_type=actor_type, error=str(error))

        completed = self._construct_reconcile_completed(trigger, trigger_event_ids, desired_types, actions, started)
        self._publish_and_observe(completed)
        self.log(
            "reconcile-completed",
            trigger=trigger,
            desired=len(desired_types),
            actions=len(actions),
        )
        return actions

    def _announce_degraded_failure(
        self,
        actor_type: str,
        desired: DesiredActor,
        cause: dict[str, Any],
        error: ProvisionerError,
    ) -> dict[str, Any]:
        """Publish visible degradation when convergence itself fails.

        An unstartable actor (for example a missing image at ``docker create``
        time) is a loud ``instance_degraded`` fact, never a silent eternal
        failure and never a control-plane crash. The announced-state
        deduplication keeps repeated scans from spamming the bus.
        """
        runtime = self._runtime_for(actor_type)
        detail = f"reconciliation failed: {error}"
        if runtime.announced is not None and runtime.announced.fact_type == PROVISIONER_INSTANCE_DEGRADED:
            self.log("instance-degraded-observed", actor_type=actor_type, detail=detail)
            return {
                "actor_type": actor_type,
                "action": "degraded",
                "container_id": None,
                "detail": detail,
            }
        expected_name = managed_container_name(actor_type)
        container = self._docker.inspect(expected_name)
        container_info = container or ContainerInfo(
            container_id="unavailable-" + actor_type,
            name=expected_name,
            image_ref=desired.image_ref,
            state="absent",
            labels={},
        )
        fact = self._construct_instance_fact(
            PROVISIONER_INSTANCE_DEGRADED,
            actor_type,
            container_info,
            desired.image_ref,
            cause,
            detail=detail,
            restart_count=runtime.restart_attempts,
        )
        self._publish_and_observe(fact)
        self.log("instance-degraded-failure", actor_type=actor_type, error=str(error))
        return {
            "actor_type": actor_type,
            "action": "degraded",
            "container_id": container_info.container_id,
            "detail": detail,
        }

    def _converge_desired_actor(
        self,
        actor_type: str,
        desired: DesiredActor,
        cause: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Converge one desired actor toward exactly one managed running container."""
        asset = self.registry.get(actor_type)
        if asset is None or asset.lifecycle_class != "permanent":
            # Accepted declarations always reference registered permanent
            # assets; defensive failure is loud, never a silent skip.
            raise ProvisionerError(
                f"desired actor {actor_type!r} has no registered permanent asset"
            )

        expected_name = managed_container_name(actor_type)
        container = self._docker.inspect(expected_name)
        actions: list[dict[str, Any]] = []

        if container is not None and not self._container_is_own_scope(container):
            # Foreign or manually created container — or a managed container
            # belonging to a different topic scope — occupies the managed
            # identity: report blocked, mutate nothing. Exactly one instance
            # runs per topic scope, and this provisioner never mutates a
            # container it did not create in its own scope.
            runtime = self._runtime_for(actor_type)
            if runtime.announced is None or runtime.announced.fact_type != PROVISIONER_INSTANCE_BLOCKED:
                if container.labels.get(MANAGED_LABEL) == "true":
                    detail = (
                        "managed container occupies the actor identity but belongs to topic scope "
                        f"{container.labels.get(TOPIC_LABEL)!r}, not {self.config.topic!r}; "
                        "the provisioner mutates nothing outside its scope"
                    )
                else:
                    detail = (
                        "unmanaged container occupies the managed actor identity "
                        f"{expected_name!r}; the provisioner mutates nothing it did not create"
                    )
                fact = self._construct_instance_fact(
                    PROVISIONER_INSTANCE_BLOCKED,
                    actor_type,
                    container,
                    container.image_ref,
                    cause,
                    detail=detail,
                )
                self._publish_and_observe(fact)
                actions.append(
                    {
                        "actor_type": actor_type,
                        "action": "blocked",
                        "container_id": container.container_id,
                        "detail": "foreign or cross-scope container occupies the managed identity",
                    }
                )
            return actions

        if container is None:
            return self._create_and_start(actor_type, desired, asset, cause)

        # Managed container exists. Wrong image → replacement through the
        # same mechanism as upgrade-by-redeclaration.
        if container.image_ref != desired.image_ref:
            actions.extend(self._replace_container(actor_type, desired, asset, container, cause))
            return actions

        if container.state == "running":
            return self._observe_running(actor_type, container, desired, cause)

        return self._restart_or_degrade(actor_type, container, desired, cause)

    def _container_is_own_scope(self, container: ContainerInfo) -> bool:
        """True only when the container is provisioner-managed in this topic scope."""
        return (
            container.labels.get(MANAGED_LABEL) == "true"
            and container.labels.get(TOPIC_LABEL) == self.config.topic
        )

    def _create_and_start(
        self,
        actor_type: str,
        desired: DesiredActor,
        asset: Asset,
        cause: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Create and start one managed container for a declared actor."""
        expected_name = managed_container_name(actor_type)
        environment = {
            env_key: desired.config[config_key]
            for config_key, env_key in asset.config_env_mapping.items()
            if config_key in desired.config
        }
        container_id = self._docker.create_container(
            name=expected_name,
            image_ref=desired.image_ref,
            labels=managed_container_labels(actor_type, desired.image_ref, self.config.topic),
            environment=environment,
            memory_mb=asset.memory_mb,
            cpu_shares=asset.cpu_shares,
            extra_hosts=desired.extra_hosts,
        )
        created_info = self._docker.inspect(expected_name)
        if created_info is None:
            raise ProvisionerError(
                f"container {expected_name!r} vanished immediately after creation"
            )
        created_fact = self._construct_instance_fact(
            PROVISIONER_INSTANCE_CREATED,
            actor_type,
            created_info,
            desired.image_ref,
            cause,
            config=dict(desired.config),
        )
        self._publish_and_observe(created_fact)

        self._docker.start_container(container_id)
        started_info = self._docker.inspect(expected_name)
        runtime = self._runtime_for(actor_type)
        runtime.restart_attempts = 0
        started_fact = self._construct_instance_fact(
            PROVISIONER_INSTANCE_STARTED,
            actor_type,
            started_info or created_info,
            desired.image_ref,
            cause,
            restart_attempt=0,
        )
        self._publish_and_observe(started_fact)
        self.log(
            "instance-created-started",
            actor_type=actor_type,
            container_id=container_id,
            image_ref=desired.image_ref,
        )
        return [
            {
                "actor_type": actor_type,
                "action": "created",
                "container_id": container_id,
                "detail": f"created and started managed container {expected_name}",
            }
        ]

    def _replace_container(
        self,
        actor_type: str,
        desired: DesiredActor,
        asset: Asset,
        container: ContainerInfo,
        cause: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Replacement reconciliation: stop/remove old, create/start new (upgrade path)."""
        actions: list[dict[str, Any]] = []
        if container.state == "running":
            self._docker.stop_container(container.container_id, self.config.stop_timeout_seconds)
            stopped_fact = self._construct_instance_fact(
                PROVISIONER_INSTANCE_STOPPED,
                actor_type,
                container,
                container.image_ref,
                cause,
                detail="replacement reconciliation: container stopped before removal",
            )
            self._publish_and_observe(stopped_fact)
            actions.append(
                {
                    "actor_type": actor_type,
                    "action": "stopped",
                    "container_id": container.container_id,
                    "detail": "stopped for image replacement",
                }
            )
        self._docker.remove_container(container.container_id, force=False)
        removed_fact = self._construct_instance_fact(
            PROVISIONER_INSTANCE_REMOVED,
            actor_type,
            container,
            container.image_ref,
            cause,
            detail="replacement reconciliation: container removed before recreation",
        )
        self._publish_and_observe(removed_fact)
        actions.extend(self._create_and_start(actor_type, desired, asset, cause))
        for action in actions:
            if action["action"] == "created":
                action["action"] = "replaced"
                action["detail"] = "replaced managed container with new pinned image"
        return actions

    def _observe_running(
        self,
        actor_type: str,
        container: ContainerInfo,
        desired: DesiredActor,
        cause: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Observe a running managed container: announce health, reset restart budget on stable runs."""
        runtime = self._runtime_for(actor_type)
        actions: list[dict[str, Any]] = []

        started_unix = _parse_docker_time(container.started_at)
        if started_unix is not None:
            running_for = self._now() - started_unix
            if running_for >= self.config.stable_run_seconds:
                if runtime.restart_attempts != 0:
                    self.log(
                        "restart-budget-reset",
                        actor_type=actor_type,
                        previous_attempts=runtime.restart_attempts,
                        running_for_seconds=round(running_for, 1),
                    )
                runtime.restart_attempts = 0

        announced = runtime.announced
        if (
            announced is None
            or announced.fact_type != PROVISIONER_INSTANCE_HEALTHY
            or announced.container_id != container.container_id
        ):
            fact = self._construct_instance_fact(
                PROVISIONER_INSTANCE_HEALTHY,
                actor_type,
                container,
                desired.image_ref,
                cause,
                restart_count=runtime.restart_attempts,
            )
            self._publish_and_observe(fact)
            actions.append(
                {
                    "actor_type": actor_type,
                    "action": "healthy",
                    "container_id": container.container_id,
                    "detail": "managed container observed running",
                }
            )
        return actions

    def _restart_or_degrade(
        self,
        actor_type: str,
        container: ContainerInfo,
        desired: DesiredActor,
        cause: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Bounded backoff restart for an exited managed container, or visible degradation."""
        runtime = self._runtime_for(actor_type)
        actions: list[dict[str, Any]] = []

        if runtime.restart_attempts >= self.config.max_restart_attempts:
            announced = runtime.announced
            if announced is None or announced.fact_type != PROVISIONER_INSTANCE_DEGRADED:
                fact = self._construct_instance_fact(
                    PROVISIONER_INSTANCE_DEGRADED,
                    actor_type,
                    container,
                    desired.image_ref,
                    cause,
                    detail=(
                        "bounded restart attempts exhausted: "
                        f"{runtime.restart_attempts} attempts; the actor is left exited and "
                        "surfaces as degraded until redeclaration or operator intervention"
                    ),
                    restart_count=runtime.restart_attempts,
                )
                self._publish_and_observe(fact)
                actions.append(
                    {
                        "actor_type": actor_type,
                        "action": "degraded",
                        "container_id": container.container_id,
                        "detail": "restart attempts exhausted",
                    }
                )
            return actions

        finished_unix = _parse_docker_time(container.finished_at)
        if finished_unix is not None:
            elapsed = self._now() - finished_unix
            backoff_delay = self.config.backoff_base_seconds * (
                2 ** max(0, runtime.restart_attempts)
            )
            if elapsed < backoff_delay:
                return actions

        next_attempt = runtime.restart_attempts + 1
        self._docker.start_container(container.container_id)
        runtime.restart_attempts = next_attempt
        started_fact = self._construct_instance_fact(
            PROVISIONER_INSTANCE_STARTED,
            actor_type,
            container,
            desired.image_ref,
            cause,
            restart_attempt=next_attempt,
        )
        self._publish_and_observe(started_fact)
        self.log(
            "instance-restarted",
            actor_type=actor_type,
            container_id=container.container_id,
            restart_attempt=next_attempt,
        )
        actions.append(
            {
                "actor_type": actor_type,
                "action": "restarted",
                "container_id": container.container_id,
                "detail": f"bounded restart attempt {next_attempt}",
            }
        )
        return actions

    def _latest_retraction_event(self, actor_type: str) -> dict[str, Any] | None:
        """The most recent bus-visible retraction fact for one actor type.

        The retraction event — never the reconciliation pass that happens to
        observe its consequences — is the true cause of the removal lifecycle
        facts. Scan-triggered reconciles race the consumer-delivered
        retraction reconcile: whichever pass performs the cleanup, causal
        attribution must root in the retraction fact itself.
        """
        latest: dict[str, Any] | None = None
        for document in self._documents:
            if not isinstance(document, dict) or document.get("type") != PROVISIONER_ACTOR_RETRACTED:
                continue
            if _payload_of(document).get("actor_type") != actor_type:
                continue
            if isinstance(document.get("id"), str) and isinstance(document.get("correlationid"), str):
                latest = document
        return latest

    def _cleanup_retracted_actor(
        self,
        actor_type: str,
        cause: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Stop and remove a managed container for a retracted (not desired) actor."""
        expected_name = managed_container_name(actor_type)
        container = self._docker.inspect(expected_name)
        if container is None or not self._container_is_own_scope(container):
            return []
        # Causal truth: the retraction fact causes the removal, never the
        # incidental reconcile trigger. Scan reconciles otherwise poach the
        # cleanup with scan-rooted correlation and the retraction-correlated
        # lifecycle facts the bus contract requires would never exist.
        fact_cause: dict[str, Any] = self._latest_retraction_event(actor_type) or cause
        actions: list[dict[str, Any]] = []
        if container.state == "running":
            self._docker.stop_container(container.container_id, self.config.stop_timeout_seconds)
            stopped_fact = self._construct_instance_fact(
                PROVISIONER_INSTANCE_STOPPED,
                actor_type,
                container,
                container.image_ref,
                fact_cause,
                detail="retraction reconciliation: managed container stopped",
            )
            self._publish_and_observe(stopped_fact)
            actions.append(
                {
                    "actor_type": actor_type,
                    "action": "stopped",
                    "container_id": container.container_id,
                    "detail": "stopped for retracted actor",
                }
            )
        self._docker.remove_container(container.container_id, force=True)
        removed_fact = self._construct_instance_fact(
            PROVISIONER_INSTANCE_REMOVED,
            actor_type,
            container,
            container.image_ref,
            fact_cause,
            detail="retraction reconciliation: managed container removed",
        )
        self._publish_and_observe(removed_fact)
        actions.append(
            {
                "actor_type": actor_type,
                "action": "removed",
                "container_id": container.container_id,
                "detail": "removed for retracted actor",
            }
        )
        self.log("instance-removed-retraction", actor_type=actor_type)
        return actions

    # -- event handling -----------------------------------------------------------

    def handle_event(self, event: dict[str, Any]) -> str:
        self.observe(event)
        event_type = event.get("type")
        if event_type == PROVISIONER_ACTOR_DECLARED:
            outcome = self.process_declaration(event)
            if outcome in ("accepted", "deduplicated"):
                self.reconcile("declaration", trigger_event=event)
                return outcome
            return outcome
        if event_type == PROVISIONER_ACTOR_RETRACTED:
            self.reconcile("retraction", trigger_event=event)
            return "retracted"
        return "observed"

    def handle_kafka_message(self, message: Any) -> str:
        event = self._decode_valid_event(message)
        if event is None:
            self.commit_message(message)
            return "invalid-ignored"
        outcome = self.handle_event(event)
        self.commit_message(message)
        return outcome

    def run_forever(self) -> None:
        self.startup_validate()
        self.log("provisioner-started", topic=self.config.topic)
        self.reconcile("startup")
        last_reconcile = self._now()
        while not self._closed:
            message = self.consumer.poll(self.config.poll_seconds)
            if message is not None:
                error = message.error()
                if error is not None:
                    if error.code() == KafkaError._PARTITION_EOF:
                        continue
                    raise ProvisionerError(f"provisioner consume failed closed: {error}")
                self.handle_kafka_message(message)
            now = self._now()
            if now - last_reconcile >= self.config.reconcile_seconds:
                self.reconcile("scan")
                last_reconcile = now

    def close(self) -> None:
        self._closed = True
        if self._consumer is not None:
            try:
                self._consumer.close()
            except Exception:
                pass
        if self._publisher is not None and hasattr(self._publisher, "close"):
            try:
                self._publisher.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Read-only operator inventory
# ---------------------------------------------------------------------------


def operator_inventory(
    documents: list[dict[str, Any]],
    docker_client: DockerClient,
    registry: AssetRegistry,
    *,
    topic: str,
) -> dict[str, Any]:
    """Rich read-only inventory of desired, live, and unmanaged factory state.

    Managed-actor truth is bus-derived: desired declarations and the latest
    instance lifecycle facts come from the ordered event log, never from
    Docker labels alone. The unmanaged scan is a live read-only Docker pass
    discovering factory-relevant containers (by name prefix) and images (by
    repository-name prefix) — including ephemeral job containers and the
    dispatcher's infrastructure footprint; it never mutates anything.
    """
    desired = build_desired_state(documents)
    known = known_actor_types(documents)

    desired_rows: list[dict[str, Any]] = []
    for actor_type in sorted(desired):
        entry = desired[actor_type]
        desired_rows.append(
            {
                "actor_type": actor_type,
                "image_ref": entry.image_ref,
                "config": dict(entry.config),
                "declaration_event_id": entry.declaration_event_id,
                "declared_at": entry.declared_at,
                "asset_registered": registry.get(actor_type) is not None,
            }
        )

    managed_rows: list[dict[str, Any]] = []
    for actor_type in sorted(known):
        last = derive_last_instance_fact(documents, actor_type)
        restart_attempts = derive_restart_attempts(documents, actor_type)
        if last is None:
            continue
        state = last.fact_type.removeprefix("ai_factory.provisioner.instance_").removesuffix(".v1")
        container = docker_client.inspect(managed_container_name(actor_type))
        managed_rows.append(
            {
                "actor_type": actor_type,
                "bus_state": state,
                "container_id": last.container_id,
                "container_name": managed_container_name(actor_type),
                "image_ref": _image_ref_of_last(documents, actor_type, last),
                "restart_attempts": restart_attempts,
                "since": last.time,
                "last_fact_event_id": last.event_id,
                "live_docker_state": container.state if container else "absent",
                "live_container_id": container.container_id if container else None,
            }
        )

    unmatched_rows: list[dict[str, Any]] = []
    for actor_type in sorted(desired):
        last = derive_last_instance_fact(documents, actor_type)
        if last is None or last.fact_type in (
            PROVISIONER_INSTANCE_REMOVED,
            PROVISIONER_INSTANCE_STOPPED,
            PROVISIONER_INSTANCE_BLOCKED,
        ):
            unmatched_rows.append(
                {
                    "actor_type": actor_type,
                    "reason": "no-live-instance-fact"
                    if last is None
                    else f"last-fact-{last.fact_type}",
                    "image_ref": desired[actor_type].image_ref,
                }
            )

    unmanaged_containers: list[dict[str, Any]] = []
    for container in docker_client.list_containers():
        if container.name.startswith(MANAGED_NAME_PREFIX) and container.labels.get(MANAGED_LABEL) == "true":
            continue
        if not container.name.startswith(FACTORY_NAME_PREFIX):
            continue
        unmanaged_containers.append(
            {
                "container_id": container.container_id,
                "name": container.name,
                "image_ref": container.image_ref,
                "state": container.state,
                "provisioner_managed": container.labels.get(MANAGED_LABEL) == "true",
                "labels": dict(container.labels),
            }
        )

    # Read-only unmanaged image scan: factory-relevant Docker images by
    # repository-name prefix (ephemeral job actor images, ad-hoc tooling
    # images, and superseded actor versions). Images referenced by the
    # current desired state are visible through the managed-actor rows
    # instead; every image here is one the Provisioner does not manage.
    desired_image_refs = {entry.image_ref for entry in desired.values()}
    unmanaged_images: list[dict[str, Any]] = []
    for image in docker_client.list_images():
        if not image.repository.startswith(FACTORY_NAME_PREFIX):
            continue
        if image.image_ref in desired_image_refs:
            continue
        unmanaged_images.append(
            {
                "image_id": image.image_id,
                "repository": image.repository,
                "tag": image.tag,
                "image_ref": image.image_ref,
                "created_at": image.created_at,
            }
        )

    reconciliations: list[dict[str, Any]] = []
    for document in documents:
        if not isinstance(document, dict) or document.get("type") != PROVISIONER_RECONCILE_COMPLETED:
            continue
        payload = _payload_of(document)
        reconciliations.append(
            {
                "event_id": str(document.get("id")),
                "time": str(document.get("time") or ""),
                "trigger": payload.get("trigger"),
                "actions": payload.get("actions", []),
            }
        )

    return {
        "topic": topic,
        "visibility": (
            "managed-actor truth is bus-derived; the unmanaged scan is a live read-only Docker pass "
            "over factory-relevant containers and images"
        ),
        "desired_actors": desired_rows,
        "managed_instances": managed_rows,
        "unmatched_desired": unmatched_rows,
        "unmanaged_factory_containers": unmanaged_containers,
        "unmanaged_factory_images": unmanaged_images,
        "recent_reconciliations": reconciliations[-10:],
    }


def _image_ref_of_last(
    documents: list[dict[str, Any]],
    actor_type: str,
    last: LastInstanceFact,
) -> str:
    for document in reversed(documents):
        if not isinstance(document, dict) or document.get("type") not in INSTANCE_FACT_TYPES:
            continue
        payload = _payload_of(document)
        if payload.get("actor_type") != actor_type:
            continue
        if str(document.get("id")) == last.event_id:
            return str(payload.get("image_ref") or "")
    return ""


__all__ = [
    "PROVISIONER_ACTOR_DECLARED",
    "PROVISIONER_ACTOR_RETRACTED",
    "PROVISIONER_DECLARATION_ACCEPTED",
    "PROVISIONER_DECLARATION_REJECTED",
    "PROVISIONER_RECONCILE_STARTED",
    "PROVISIONER_RECONCILE_COMPLETED",
    "PROVISIONER_INSTANCE_CREATED",
    "PROVISIONER_INSTANCE_STARTED",
    "PROVISIONER_INSTANCE_HEALTHY",
    "PROVISIONER_INSTANCE_DEGRADED",
    "PROVISIONER_INSTANCE_STOPPED",
    "PROVISIONER_INSTANCE_REMOVED",
    "PROVISIONER_INSTANCE_BLOCKED",
    "INSTANCE_FACT_TYPES",
    "PROVISIONER_FACT_TYPES",
    "ALLOWED_PROVISIONER_TOPICS",
    "PROVISIONER_SOURCE",
    "PROVISIONER_ACTOR",
    "MANAGED_LABEL",
    "ACTOR_TYPE_LABEL",
    "IMAGE_REF_LABEL",
    "TOPIC_LABEL",
    "MANAGED_BY_LABEL",
    "MANAGED_NAME_PREFIX",
    "FACTORY_NAME_PREFIX",
    "managed_container_name",
    "managed_container_labels",
    "ProvisionerError",
    "AssetRegistryError",
    "Asset",
    "AssetRegistry",
    "DeclarationEvaluation",
    "evaluate_declaration",
    "image_ref_is_pinned",
    "image_repo_of",
    "DesiredActor",
    "build_desired_state",
    "known_actor_types",
    "LastInstanceFact",
    "derive_last_instance_fact",
    "derive_restart_attempts",
    "ContainerInfo",
    "ImageInfo",
    "docker_stderr_reports_missing",
    "DockerClient",
    "SubprocessDockerClient",
    "ProvisionerConfig",
    "Provisioner",
    "operator_inventory",
]
