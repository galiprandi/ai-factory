"""Validation and loading of the declarative MP-12 actor catalog.

The catalog is intentionally small and declarative. Loading is fail-closed:
missing files, malformed JSON, unknown event types, duplicate type reactions,
and malformed runtime specifications all raise ``ActorCatalogError`` before a
dispatcher may start.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_factory_events import Contract

DEFAULT_ACTOR_CATALOG_PATH = (
    Path(__file__).resolve().parent.parent / "contracts" / "actors" / "actor-catalog.v1.json"
)
_ACTOR_SUFFIX_RE = re.compile(r"^[a-z0-9]+(?:[._:-][a-z0-9]+)*$")
_CATALOG_IDENTITY_RE = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")


class ActorCatalogError(ValueError):
    """The actor catalog is missing, corrupt, or unsafe to use."""


@dataclass(frozen=True)
class AuthMountSpec:
    """Generic runtime-injected authentication material for one actor.

    The catalog carries locations, never credential values. Each host file or
    directory is bind-mounted read-only at the declared container path when
    the job starts. This is deliberately shape-agnostic: harness-specific
    authentication layouts live in deploy-time catalog data, not in runtime
    core conditionals.
    """

    host_path: str
    container_path: str


@dataclass(frozen=True)
class RuntimeSpec:
    image: str
    command: tuple[str, ...]
    cpu_limit: str
    memory_limit: str
    pids_limit: int
    timeout_seconds: float
    environment: tuple[tuple[str, str], ...] = ()
    auth_mounts: tuple[AuthMountSpec, ...] = ()


@dataclass(frozen=True)
class GitDeliverySpec:
    """MP-14 catalog schema extension: declares an actor git-enabled.

    Presence of this spec on an actor entry switches the job lifecycle to the
    git-delivery wrapper: prepare_workdir -> mount -> agent run -> inspect ->
    push -> open PR -> mechanical completion emission. The target repository
    and base branch are never catalogued here; they arrive per-pitch through
    the deterministic routing block.
    """

    actor_name: str
    actor_email: str
    branch_prefix: str


@dataclass(frozen=True)
class MergerSpec:
    """MP-16/17 catalog schema extension: declares an actor the merger.

    Presence of this spec switches the job lifecycle to the merger wrapper:
    deterministic precondition correlation (same-commit same-chain audit pass
    AND green check states) -> merge input acquisition through the adapter ->
    containerized stochastic risk arbitration -> mechanical verdict validation
    -> merge execution or exactly-one human escalation. The spec carries no
    semantic configuration; it is a lifecycle marker. Unknown fields are
    rejected fail-closed.
    """


@dataclass(frozen=True)
class GatekeeperSpec:
    """MP-25 catalog schema extension: declares an actor the intake gatekeeper.

    Presence of this spec switches the job lifecycle to the intake wrapper:
    repository-state acquisition -> deterministic mechanical checks ->
    containerized semantic buildability judgment only when needed ->
    mechanical verdict validation -> intake verdict emission and, for
    buildable verdicts, deterministic transposition into the pre-existing
    pitch.approved build-chain entry. The spec carries no semantic
    configuration; it is a lifecycle marker. Unknown fields are rejected
    fail-closed.
    """


@dataclass(frozen=True)
class AuditSpec:
    """MP-15 catalog schema extension: declares an actor an auditor.

    Presence of this spec switches the job lifecycle to the audit wrapper:
    causal pitch lookup -> audit input acquisition through the adapter ->
    containerized semantic judgment -> mechanical verdict validation ->
    audit.completed emission. The spec carries no semantic configuration;
    it is a lifecycle marker. Unknown fields are rejected fail-closed.
    """


@dataclass(frozen=True)
class ActorEntry:
    catalog_identity: str
    actor_identity_suffix: str
    reacts_to: tuple[str, ...]
    expected_completion_fact_types: tuple[str, ...]
    runtime: RuntimeSpec
    git: GitDeliverySpec | None = None
    audit: AuditSpec | None = None
    merger: MergerSpec | None = None
    gatekeeper: GatekeeperSpec | None = None
    # Additive optional lifecycle name resolving through the dispatcher's
    # declarative LIFECYCLE_HANDLERS registry. Entries without this field
    # behave exactly as before: dispatch falls back to the legacy boolean
    # markers above. The string is declarative data only; it names an entry
    # in the registry, it is never evaluated.
    lifecycle: str | None = None

    @property
    def actor_urn(self) -> str:
        return f"urn:ai-factory:actor:{self.actor_identity_suffix}"


@dataclass(frozen=True)
class ActorCatalog:
    catalog_version: int
    actors: tuple[ActorEntry, ...]
    path: Path

    def actor_for_type(self, event_type: str) -> ActorEntry | None:
        matches = [actor for actor in self.actors if event_type in actor.reacts_to]
        if len(matches) > 1:
            raise ActorCatalogError(
                f"catalog is corrupt: event type {event_type!r} matches multiple actors"
            )
        return matches[0] if matches else None


def _fail(path: Path, detail: str) -> None:
    raise ActorCatalogError(f"invalid actor catalog {path}: {detail}")


def _required_object(value: Any, name: str, path: Path) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(path, f"{name} must be a JSON object")
    return value


def _nonempty_string(value: Any, name: str, path: Path) -> str:
    if not isinstance(value, str) or not value:
        _fail(path, f"{name} must be a non-empty string")
    return value


def _string_tuple(value: Any, name: str, path: Path) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item for item in value):
        _fail(path, f"{name} must be a non-empty array of non-empty strings")
    result = tuple(value)
    if len(set(result)) != len(result):
        _fail(path, f"{name} contains duplicates")
    return result


def load_actor_catalog(
    path: str | Path = DEFAULT_ACTOR_CATALOG_PATH,
    *,
    contract: Contract | None = None,
) -> ActorCatalog:
    """Load and strictly validate the actor catalog, failing closed on corruption."""

    catalog_path = Path(path)
    try:
        raw = catalog_path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ActorCatalogError(f"actor catalog is missing: {catalog_path}") from error
    except OSError as error:
        raise ActorCatalogError(f"cannot read actor catalog {catalog_path}: {error}") from error
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ActorCatalogError(
            f"actor catalog {catalog_path} is malformed JSON at line {error.lineno}: {error.msg}"
        ) from error
    document = _required_object(document, "catalog root", catalog_path)
    allowed_root = {"catalog_version", "description", "actors"}
    unknown = sorted(set(document) - allowed_root)
    if unknown:
        _fail(catalog_path, f"unknown root fields: {', '.join(unknown)}")
    if document.get("catalog_version") != 1:
        _fail(catalog_path, "catalog_version must be exactly 1")
    actors_value = document.get("actors")
    if not isinstance(actors_value, list) or not actors_value:
        _fail(catalog_path, "actors must be a non-empty array")

    if contract is None:
        contract = Contract.load()
    registered_types = set(contract.registry_entries)

    actors: list[ActorEntry] = []
    identities: set[str] = set()
    reacted_types: set[str] = set()
    for index, raw_actor in enumerate(actors_value):
        label = f"actors[{index}]"
        actor_doc = _required_object(raw_actor, label, catalog_path)
        required_actor = {
            "catalog_identity",
            "actor_identity_suffix",
            "reacts_to",
            "expected_completion_fact_types",
            "runtime",
        }
        allowed_actor = required_actor | {"git", "audit", "merger", "gatekeeper", "lifecycle"}
        unknown_actor = sorted(set(actor_doc) - allowed_actor)
        if unknown_actor:
            _fail(catalog_path, f"{label} has unknown fields: {', '.join(unknown_actor)}")
        missing = sorted(required_actor - set(actor_doc))
        if missing:
            _fail(catalog_path, f"{label} misses required fields: {', '.join(missing)}")

        catalog_identity = _nonempty_string(actor_doc["catalog_identity"], f"{label}.catalog_identity", catalog_path)
        if _CATALOG_IDENTITY_RE.fullmatch(catalog_identity) is None:
            _fail(catalog_path, f"{label}.catalog_identity has unsupported syntax")
        if catalog_identity in identities:
            _fail(catalog_path, f"duplicate catalog identity {catalog_identity!r}")
        identities.add(catalog_identity)

        suffix = _nonempty_string(actor_doc["actor_identity_suffix"], f"{label}.actor_identity_suffix", catalog_path)
        if _ACTOR_SUFFIX_RE.fullmatch(suffix) is None:
            _fail(catalog_path, f"{label}.actor_identity_suffix cannot form a contract actor URN")

        reacts_to = _string_tuple(actor_doc["reacts_to"], f"{label}.reacts_to", catalog_path)
        expected = _string_tuple(
            actor_doc["expected_completion_fact_types"],
            f"{label}.expected_completion_fact_types",
            catalog_path,
        )
        unknown_types = sorted((set(reacts_to) | set(expected)) - registered_types)
        if unknown_types:
            _fail(catalog_path, f"{label} references unregistered event types: {', '.join(unknown_types)}")
        overlap = set(reacts_to) & reacted_types
        if overlap:
            _fail(catalog_path, f"multiple actors react to event types: {', '.join(sorted(overlap))}")
        reacted_types.update(reacts_to)

        runtime_doc = _required_object(actor_doc["runtime"], f"{label}.runtime", catalog_path)
        required_runtime = {"image", "command", "cpu_limit", "memory_limit", "pids_limit", "timeout_seconds"}
        allowed_runtime = required_runtime | {"environment", "auth_mounts"}
        unknown_runtime = sorted(set(runtime_doc) - allowed_runtime)
        if unknown_runtime:
            _fail(catalog_path, f"{label}.runtime has unknown fields: {', '.join(unknown_runtime)}")
        missing_runtime = sorted(required_runtime - set(runtime_doc))
        if missing_runtime:
            _fail(catalog_path, f"{label}.runtime misses required fields: {', '.join(missing_runtime)}")
        image = _nonempty_string(runtime_doc["image"], f"{label}.runtime.image", catalog_path)
        command = _string_tuple(runtime_doc["command"], f"{label}.runtime.command", catalog_path)
        cpu = _nonempty_string(runtime_doc["cpu_limit"], f"{label}.runtime.cpu_limit", catalog_path)
        memory = _nonempty_string(runtime_doc["memory_limit"], f"{label}.runtime.memory_limit", catalog_path)
        pids = runtime_doc["pids_limit"]
        timeout = runtime_doc["timeout_seconds"]
        if not isinstance(pids, int) or pids < 1:
            _fail(catalog_path, f"{label}.runtime.pids_limit must be a positive integer")
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            _fail(catalog_path, f"{label}.runtime.timeout_seconds must be positive")

        environment_value = runtime_doc.get("environment", {})
        if not isinstance(environment_value, dict):
            _fail(catalog_path, f"{label}.runtime.environment must be a JSON object")
        environment: list[tuple[str, str]] = []
        for env_name, env_value in environment_value.items():
            if not isinstance(env_name, str) or not env_name or "=" in env_name:
                _fail(catalog_path, f"{label}.runtime.environment has an invalid variable name")
            if not isinstance(env_value, str):
                _fail(catalog_path, f"{label}.runtime.environment.{env_name} must be a string")
            sensitive_name = any(word in env_name.upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD"))
            if sensitive_name:
                _fail(catalog_path, f"{label}.runtime.environment.{env_name} has a credential-shaped name")
            environment.append((env_name, env_value))

        auth_mounts_value = runtime_doc.get("auth_mounts", [])
        if not isinstance(auth_mounts_value, list):
            _fail(catalog_path, f"{label}.runtime.auth_mounts must be an array")
        auth_mounts: list[AuthMountSpec] = []
        seen_container_paths: set[str] = set()
        for mount_index, raw_mount in enumerate(auth_mounts_value):
            mount_label = f"{label}.runtime.auth_mounts[{mount_index}]"
            mount_doc = _required_object(raw_mount, mount_label, catalog_path)
            allowed_mount = {"host_path", "container_path"}
            unknown_mount = sorted(set(mount_doc) - allowed_mount)
            if unknown_mount:
                _fail(catalog_path, f"{mount_label} has unknown fields: {', '.join(unknown_mount)}")
            missing_mount = sorted(allowed_mount - set(mount_doc))
            if missing_mount:
                _fail(catalog_path, f"{mount_label} misses required fields: {', '.join(missing_mount)}")
            host_path = _nonempty_string(mount_doc["host_path"], f"{mount_label}.host_path", catalog_path)
            container_path = _nonempty_string(mount_doc["container_path"], f"{mount_label}.container_path", catalog_path)
            if not container_path.startswith("/") or ".." in Path(container_path).parts:
                _fail(catalog_path, f"{mount_label}.container_path must be an absolute non-traversing path")
            if container_path in seen_container_paths:
                _fail(catalog_path, f"{label}.runtime.auth_mounts contains duplicate container paths")
            seen_container_paths.add(container_path)
            auth_mounts.append(AuthMountSpec(host_path=host_path, container_path=container_path))
        git_spec: GitDeliverySpec | None = None
        if "git" in actor_doc:
            git_doc = _required_object(actor_doc["git"], f"{label}.git", catalog_path)
            allowed_git = {"actor_name", "actor_email", "branch_prefix"}
            unknown_git = sorted(set(git_doc) - allowed_git)
            if unknown_git:
                _fail(catalog_path, f"{label}.git has unknown fields: {', '.join(unknown_git)}")
            missing_git = sorted(allowed_git - set(git_doc))
            if missing_git:
                _fail(catalog_path, f"{label}.git misses required fields: {', '.join(missing_git)}")
            actor_name = _nonempty_string(git_doc["actor_name"], f"{label}.git.actor_name", catalog_path)
            actor_email = _nonempty_string(git_doc["actor_email"], f"{label}.git.actor_email", catalog_path)
            branch_prefix = _nonempty_string(git_doc["branch_prefix"], f"{label}.git.branch_prefix", catalog_path)
            if branch_prefix.endswith("/") or branch_prefix.startswith("/") or ".." in branch_prefix or " " in branch_prefix:
                _fail(catalog_path, f"{label}.git.branch_prefix has unsupported syntax")
            git_spec = GitDeliverySpec(actor_name=actor_name, actor_email=actor_email, branch_prefix=branch_prefix)
        audit_spec: AuditSpec | None = None
        if "audit" in actor_doc:
            audit_doc = _required_object(actor_doc["audit"], f"{label}.audit", catalog_path)
            if audit_doc:
                _fail(catalog_path, f"{label}.audit carries unknown fields: {', '.join(sorted(audit_doc))}")
            if git_spec is not None:
                _fail(catalog_path, f"{label} cannot be both git-enabled and an auditor")
            audit_spec = AuditSpec()
        gatekeeper_spec: GatekeeperSpec | None = None
        if "gatekeeper" in actor_doc:
            gatekeeper_doc = _required_object(actor_doc["gatekeeper"], f"{label}.gatekeeper", catalog_path)
            if gatekeeper_doc:
                _fail(catalog_path, f"{label}.gatekeeper carries unknown fields: {', '.join(sorted(gatekeeper_doc))}")
            if git_spec is not None or audit_spec is not None:
                _fail(catalog_path, f"{label} cannot combine the gatekeeper lifecycle with git/audit lifecycles")
            gatekeeper_spec = GatekeeperSpec()
        merger_spec: MergerSpec | None = None
        if "merger" in actor_doc:
            merger_doc = _required_object(actor_doc["merger"], f"{label}.merger", catalog_path)
            if merger_doc:
                _fail(catalog_path, f"{label}.merger carries unknown fields: {', '.join(sorted(merger_doc))}")
            if git_spec is not None or audit_spec is not None or gatekeeper_spec is not None:
                _fail(catalog_path, f"{label} cannot combine the merger lifecycle with git/audit/gatekeeper lifecycles")
            merger_spec = MergerSpec()
        lifecycle_name: str | None = None
        if "lifecycle" in actor_doc:
            lifecycle_name = _nonempty_string(actor_doc["lifecycle"], f"{label}.lifecycle", catalog_path)
            if _CATALOG_IDENTITY_RE.fullmatch(lifecycle_name) is None:
                _fail(catalog_path, f"{label}.lifecycle has unsupported syntax")

        actors.append(
            ActorEntry(
                catalog_identity=catalog_identity,
                actor_identity_suffix=suffix,
                reacts_to=reacts_to,
                expected_completion_fact_types=expected,
                git=git_spec,
                audit=audit_spec,
                merger=merger_spec,
                gatekeeper=gatekeeper_spec,
                lifecycle=lifecycle_name,
                runtime=RuntimeSpec(
                    image=image,
                    command=command,
                    cpu_limit=cpu,
                    memory_limit=memory,
                    pids_limit=pids,
                    timeout_seconds=float(timeout),
                    environment=tuple(environment),
                    auth_mounts=tuple(auth_mounts),
                ),
            )
        )
    return ActorCatalog(catalog_version=1, actors=tuple(actors), path=catalog_path)
