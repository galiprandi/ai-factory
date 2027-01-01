"""Ephemeral containerized ACP execution runtime for dispatcher jobs."""

from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import acp
from acp.schema import Implementation, McpServerStdio, TextContentBlock

from ai_factory_runtime.acp_metadata import RawAcpSessionMetadataCapture
from ai_factory_runtime.catalog import ActorEntry, AuthMountSpec
from ai_factory_runtime.delivery import CONTAINER_WORKDIR, DeliveryContext, build_prompt
from ai_factory_runtime.model_probe import probe_model_capacity
from ai_factory_runtime.usage import acp_json_value, build_usage_accounting

DEFAULT_JOB_LOG_ROOT = Path(".factory/dispatcher-state/job-logs")
BUILDER_MCP_PIPE_PATH = "/pipe/dumb_pipe_mcp.py"
CONTAINER_HOME = "/home/builder"

# Bounded teardown budget (teardown-ordering deadlock fix; forensic case
# 2026-12-28T231500Z). Every wait executed on the job failure/teardown path
# is mechanically bounded by an explicit timeout: a single unbounded await on
# that path is a factory-death bug by definition, because it can park the
# dispatcher forever behind an unresponsive agent process.
#
# ``ACP_SHUTDOWN_TIMEOUT_SECONDS`` is the library transport's own graceful
# shutdown window (unchanged from the MP-21 mitigation). The transport's
# worst-case graceful unwind is that window twice (stdin-close wait, then
# terminate wait, then kill), about ten seconds plus reap overhead.
# ``TRANSPORT_TEARDOWN_TIMEOUT_SECONDS`` therefore sits at 3x that worst
# case: the bound is a safety net against a wedged transport and can never
# fire on a healthy-but-slow success-path teardown, whose semantics must
# remain exactly as before this fix.
ACP_SHUTDOWN_TIMEOUT_SECONDS = 5.0
SPAWN_STARTUP_TIMEOUT_SECONDS = 30.0
PROCESS_KILL_WAIT_SECONDS = 2.0
CONTAINER_REMOVE_TIMEOUT_SECONDS = 3.0
TRANSPORT_TEARDOWN_TIMEOUT_SECONDS = 30.0
STDERR_COLLECT_TIMEOUT_SECONDS = 1.0

# Bounded checkpoint transcript retention (quadratic-rewrite fix; root cause
# journal 20261228T231500Z Defect A). The checkpoint is operational recovery
# state rewritten per session update: persisting the full wire transcript in
# it made every rewrite O(N) in accumulated messages, i.e. O(N^2) total I/O
# and serialization CPU per session. The transcript is debugging evidence,
# not recovery state, so the checkpoint retains only a bounded tail of the
# most recent entries — sufficient for live debugging — while the complete
# transcript is written exactly once into the finalized job record.
# Mechanically, serialized checkpoint size is then bounded by a constant
# regardless of session length. 500 entries is order-of-hundreds of messages
# of live debugging context, far above single digits.
CHECKPOINT_TRANSCRIPT_TAIL_LIMIT = 500


def _bounded_transcript(entries: list[Any]) -> list[Any]:
    """Return the bounded tail of one transcript list for checkpoint writes."""

    if len(entries) <= CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:
        return list(entries)
    return list(entries[-CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:])


def _bounded_usage_accounting(accounting: dict[str, Any]) -> dict[str, Any]:
    """Cap the raw usage-evidence lists inside one usage-accounting object.

    Counts, token measurement, prompt-response usage, and the final native
    cost report are the recovery/operational content and stay complete and
    exact; only the raw per-update evidence lists (debugging evidence, same
    classification as the wire transcript) are tail-bounded so checkpoint
    size stays mechanically capped even when every session update carries
    usage data.
    """

    bounded = dict(accounting)
    for key in ("usage_updates", "native_cost_reports"):
        entries = bounded.get(key)
        if isinstance(entries, list) and len(entries) > CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:
            bounded[key] = list(entries[-CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:])
    return bounded


class DockerUnavailableError(RuntimeError):
    """Docker cannot be used; dispatcher startup must fail closed."""


# Self-healing actor image pre-flight (image-prune incident fix; journal
# 20261230T003500Z and the 2026-12-31/2027-01-01 recurrence). Locally-built
# actor images are unreferenced between ephemeral jobs, so external cleanup
# (image prune timers) can silently delete them. Before this machinery, the
# first symptom was a doomed container launch dying with "pull access denied"
# surfaced as a generic ACP connection failure — discovered only after three
# retries and an operator escalation. The pre-flight verifies the pinned image
# exists locally BEFORE any launch attempt, may execute the repository-owned
# pinned build script exactly once per job as a bounded recovery action, and
# otherwise fails fast with a distinct image-missing outcome.
#
# Hard bound on the rebuild subprocess. Rebuilds are repository-owned pinned
# scripts with their own SHA verification; the timeout exists so a wedged
# build can never park the dispatcher. Twenty minutes is far above the
# measured worst case for the pinned actor builds while remaining a hard
# bound by construction.
IMAGE_INSPECT_TIMEOUT_SECONDS = 10.0
IMAGE_REBUILD_TIMEOUT_SECONDS = 1200.0
_IMAGE_MISSING_OUTCOME = "image-missing"
_MODEL_PROBE_FAILED_OUTCOME = "model-probe-failed"
_ACTOR_DIR_NAME_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


def image_present_locally(image: str, *, timeout_seconds: float = IMAGE_INSPECT_TIMEOUT_SECONDS) -> bool:
    """Whether the pinned image reference exists in the local Docker host.

    Inspection is read-only daemon state; it never pulls. Any error
    (timeout, missing daemon answer, nonzero inspect) is treated as absent
    so the launch decision fails closed toward the rebuild/fast-fail path
    rather than toward a doomed launch.
    """

    try:
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


def resolve_actor_build_script(actor: ActorEntry, *, repo_root: Path | None = None) -> Path | None:
    """Resolve the repository-owned build script for one actor, or None.

    The mapping is a deterministic convention, not catalog configuration:
    every actor directory under ``actors/`` that owns a ``build-image.sh``
    is scanned, and the script is selected when the actor's pinned image
    reference matches the script's own default/pinned image name (the
    ``IMAGE_NAME="${1:-<name>}"`` / ``IMAGE_REF="${1:-<name>}"`` convention
    every repository build script follows, where several scripts may pin
    the same shared image — the first match in sorted directory order
    wins, and all matching scripts build the same image by construction
    of the convention). A script whose declared default does not match is
    never selected; catalog entries whose image no repository script pins
    simply get no rebuild option. The catalog itself is unchanged.
    """

    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parent.parent
    actors_root = (root / "actors").resolve()
    image = actor.runtime.image
    if not actors_root.is_dir():
        return None
    for actor_dir in sorted(actors_root.iterdir()):
        if not actor_dir.is_dir() or _ACTOR_DIR_NAME_RE.fullmatch(actor_dir.name) is None:
            continue
        script = (actor_dir / "build-image.sh").resolve()
        try:
            script.relative_to(actors_root)
        except ValueError:
            continue
        if not script.is_file() or script.is_symlink():
            continue
        try:
            text = script.read_text(encoding="utf-8")
        except OSError:
            continue
        # The script is repository-owned and pinned; selecting it requires
        # that its own pinned default image reference is exactly the
        # catalog-pinned reference. This prevents ever building the wrong
        # image for an actor.
        if re.search(r'^IMAGE_(?:NAME|REF)="\$\{1:-' + re.escape(image) + r'\}"', text, re.MULTILINE):
            return script
    return None
    actors_root = (root / "actors").resolve()
    for candidate in candidates:
        if _ACTOR_DIR_NAME_RE.fullmatch(candidate) is None:
            continue
        script = (actors_root / candidate / "build-image.sh").resolve()
        try:
            script.relative_to(actors_root)
        except ValueError:
            continue
        if script.is_file() and not script.is_symlink():
            return script
    return None


def rebuild_actor_image(
    actor: ActorEntry,
    script: Path,
    *,
    timeout_seconds: float = IMAGE_REBUILD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Execute the repository-owned pinned build script once, bounded in time.

    The script receives the pinned image reference as its single argument,
    matching every existing actor build script's ``IMAGE_NAME="${1:-...}"``
    convention. The rebuild executes only repository-owned pinned scripts;
    whatever SHA verification and network access the script itself performs
    is unchanged script behavior. No output content is trusted: success is
    decided by exit status plus a post-build local re-inspection performed
    by the caller.
    """

    evidence: dict[str, Any] = {
        "script": str(script),
        "image": actor.runtime.image,
        "timeout_seconds": timeout_seconds,
    }
    try:
        result = subprocess.run(
            ["bash", str(script), actor.runtime.image],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        evidence.update({"outcome": "timeout", "returncode": None})
        return evidence
    except OSError as error:
        evidence.update({"outcome": "spawn-error", "error": f"{type(error).__name__}: {error}", "returncode": None})
        return evidence
    evidence.update(
        {
            "outcome": "exited",
            "returncode": result.returncode,
            # Bounded tails: build output is operational debugging evidence,
            # never parsed for semantic decisions.
            "stdout_tail": result.stdout[-4000:],
            "stderr_tail": result.stderr[-4000:],
        }
    )
    return evidence


def image_missing_failure_reason(actor: ActorEntry, preflight: dict[str, Any]) -> str:
    """The precise image-missing failure reason, distinct from ACP errors."""

    rebuild = preflight.get("rebuild")
    if rebuild is None:
        detail = "no repository-owned build script exists for this actor"
    elif rebuild.get("outcome") == "timeout":
        detail = f"the repository-owned rebuild exceeded its bounded timeout ({rebuild.get('timeout_seconds')}s) and was aborted"
    elif rebuild.get("outcome") == "spawn-error":
        detail = f"the repository-owned rebuild could not start: {rebuild.get('error')}"
    elif rebuild.get("returncode") != 0:
        detail = f"the repository-owned rebuild exited with status {rebuild.get('returncode')}"
    else:
        detail = "the repository-owned rebuild completed but the image is still absent locally"
    return (
        f"pinned actor image {actor.runtime.image!r} is absent from the local Docker host "
        f"(external cleanup prunes unreferenced locally-built images) and {detail}; "
        "the job was never launched. Operator action: rebuild the image with the actor's "
        "pinned build-image.sh or investigate the rebuild failure evidence in this job log, "
        "then re-dispatch. This is an infrastructure-custody failure, not an ACP/agent failure."
    )


@dataclass(frozen=True)
class JobResult:
    job_id: str
    outcome: str
    exit_code: int | None
    error: str | None
    log_path: Path
    started_at: float
    finished_at: float
    # MP-15 escalation-terminal semantics: when the agent escalated through the
    # mediated request_human_help channel, the dispatcher sets the intervention
    # fact id here so the retry machinery can terminate the chain instead of
    # re-dispatching. Construction in this module never sets it.
    mediated_escalation_id: str | None = None
    # MP-21: true when the ACP prompt response was captured before container
    # teardown. A negative/nonzero teardown exit after that point is truthful
    # process evidence, but it is not a session failure.
    session_completed: bool = False
    # MP-24: raw protocol-level session metadata captured at the ACP wire
    # boundary.  The dispatcher passes this object through verbatim when it
    # emits completion facts; None means the session produced no capturable
    # metadata and never receives a fabricated substitute.
    acp_session_metadata: dict[str, Any] | None = None


def write_json_atomic(
    path: Path,
    document: dict[str, Any],
    *,
    redact: bool = False,
    auth_mounts: tuple[AuthMountSpec, ...] = (),
) -> None:
    """Write one JSON evidence artifact atomically.

    This is the MP-21 execution-checkpoint primitive: plain files, atomic
    rename, no host identity, no machine-local locking semantics. The writer
    process is single-threaded for a given job artifact; recovery decisions
    are made later from persisted content rather than from locks.

    Durability layering (MP-21 audit correction): the temporary file content
    is fsynced before the atomic rename and the containing directory is
    fsynced after it. The artifact is therefore crash-recoverable for factory
    process/container death by construction, and additionally ordered for
    host power-loss on a surviving filesystem whose writeback semantics
    honor fsync. Filesystem or device destruction remains out of scope: no
    local file primitive can survive loss of the volume itself.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(document, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    if redact:
        serialized = _redact_harness_auth(serialized, auth_mounts)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(serialized)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    try:
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(directory_fd)
    except OSError:
        pass
    finally:
        os.close(directory_fd)


class JobCheckpointWriter:
    """Incrementally persist the latest execution checkpoint for one job.

    The checkpoint is operational recovery state, not a domain fact. It is
    rewritten in place as execution advances; every write is atomic, so a
    violent death leaves either the previous complete checkpoint or the newer
    complete checkpoint, never a torn file.
    """

    def __init__(
        self,
        path: Path,
        *,
        job_id: str,
        actor: ActorEntry,
        triggering_event_id: str,
        attempt: int | None = None,
        redact: bool = False,
        auth_mounts: tuple[AuthMountSpec, ...] = (),
    ) -> None:
        self.path = path
        self.redact = redact
        self.auth_mounts = auth_mounts
        self.state: dict[str, Any] = {
            "checkpoint_schema_version": 1,
            "job_id": job_id,
            "actor_catalog_identity": actor.catalog_identity,
            "actor_identity": actor.actor_urn,
            "triggering_event_id": triggering_event_id,
            "attempt": attempt,
            "lifecycle_stage": "checkpoint-initialized",
            "stage_history": [],
            "checkpoint_updated_at_unix": time.time(),
        }

    def write(self, stage: str, **fields: Any) -> None:
        self.state.update(fields)
        prior_stage = self.state.get("lifecycle_stage")
        history = self.state.setdefault("stage_history", [])
        if isinstance(history, list) and prior_stage != stage:
            history.append({"stage": prior_stage, "observed_before_unix": self.state.get("checkpoint_updated_at_unix")})
        self.state["lifecycle_stage"] = stage
        self.state["checkpoint_updated_at_unix"] = time.time()
        write_json_atomic(self.path, self.state, redact=self.redact, auth_mounts=self.auth_mounts)


class RecordingClient:
    """Minimal ACP client that records session update summaries.

    ``request_permission`` auto-approves every permission request by picking
    the first non-reject option. The factory runtime is the operator of the
    ephemeral job environment: there is no human in the loop inside a job,
    and the containment boundary is the container plus the credential-free
    workdir, not per-action interactive approval. Refusing-by-default would
    deadlock every real agent job.
    """

    def __init__(self) -> None:
        self.session_updates: list[dict[str, Any]] = []
        self.permission_requests: list[dict[str, Any]] = []
        self.checkpoint_callback: Any = None

    async def session_update(self, session_id: str, update: Any, **_kwargs: Any) -> None:
        rendered = update.model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(update, "model_dump") else repr(update)
        self.session_updates.append({"session_id": session_id, "update": rendered})
        if self.checkpoint_callback is not None:
            self.checkpoint_callback()

    async def request_permission(self, session_id: str, tool_call: Any, options: list[Any], **kwargs: Any) -> Any:
        from acp.schema import AllowedOutcome, RequestPermissionResponse

        chosen = None
        for option in options:
            kind = str(getattr(option, "kind", "") or "")
            if "reject" not in kind:
                chosen = option
                break
        if chosen is None and options:
            chosen = options[0]
        self.permission_requests.append(
            {
                "session_id": session_id,
                "tool_call_title": getattr(tool_call, "title", None),
                "option_id": getattr(chosen, "option_id", None),
            }
        )
        if chosen is None:
            from acp.schema import DeniedOutcome

            return RequestPermissionResponse(outcome=DeniedOutcome())
        return RequestPermissionResponse(
            outcome=AllowedOutcome(optionId=chosen.option_id)
        )


def check_docker_available() -> None:
    try:
        result = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DockerUnavailableError(f"docker is unavailable: {type(error).__name__}: {error}") from error
    if result.returncode != 0:
        raise DockerUnavailableError(
            "docker is unavailable or the current user cannot access the daemon: "
            + result.stderr.strip()
        )


def _safe_log_text(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True)
    except Exception:
        return repr(value)


def _sensitive_json_values(value: Any) -> list[str]:
    """Collect credential-shaped string values from one parsed JSON document."""

    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key).lower()
            sensitive_key = any(word in key_text for word in ("key", "token", "secret", "password"))
            if sensitive_key and isinstance(child, str) and len(child) >= 8:
                found.append(child)
            found.extend(_sensitive_json_values(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_sensitive_json_values(child))
    return found


def _auth_material_from_file(path: Path) -> list[str]:
    """Extract credential-shaped values from one injected auth file, in memory only."""

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    material: list[str] = []
    try:
        material.extend(_sensitive_json_values(json.loads(text)))
    except Exception:
        pass
    for line in text.splitlines():
        stripped = line.strip()
        if "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        value = value.strip().strip('"').strip("'")
        key_text = key.strip().lower()
        if any(word in key_text for word in ("key", "token", "secret", "password")) and len(value) >= 8:
            material.append(value)
    # Some harnesses use a small credential-identity or raw key/token file with
    # no key=value structure. Its whole content is credential material for
    # redaction. This rule remains generic: it depends only on the shape of the
    # catalog-declared auth filename, never on a harness identity.
    if any(word in path.name.lower() for word in ("credential", "key", "token", "secret", "password")):
        compact = text.strip()
        if len(compact) >= 8:
            material.append(compact)
    return list(dict.fromkeys(material))


def _harness_auth_material(auth_mounts: tuple[AuthMountSpec, ...] = ()) -> list[str]:
    """Extract injected harness credential values in memory only, for redaction.

    The material is used exclusively for redaction of job logs: if any auth
    value ever echoes into protocol traffic or container stderr, it is
    scrubbed before the log persists. Nothing here is written anywhere. The
    mechanism is generic over catalog-declared auth mounts; it has no
    harness-named branching.
    """

    material: list[str] = []
    for mount in auth_mounts:
        path = Path(mount.host_path).expanduser()
        try:
            if path.is_file():
                material.extend(_auth_material_from_file(path))
            elif path.is_dir():
                for child in sorted(item for item in path.rglob("*") if item.is_file()):
                    material.extend(_auth_material_from_file(child))
        except OSError:
            continue
    return list(dict.fromkeys(material))


def _redact_harness_auth(serialized: str, auth_mounts: tuple[AuthMountSpec, ...] = ()) -> str:
    for secret_value in _harness_auth_material(auth_mounts):
        serialized = serialized.replace(secret_value, "***REDACTED***")
    return serialized


def _home_scoped_auth_parent_dirs(auth_mounts: tuple[AuthMountSpec, ...]) -> list[str]:
    """Return ephemeral writable parent directories needed by home-scoped auth files.

    Docker creates missing intermediate directories for nested bind-mount targets
    as root. That interacts badly with the intended containment shape once the
    job runs as the host user: a harness could read its injected file but could
    not write runtime state beside it. The runtime therefore mounts small tmpfs
    filesystems at the generic parent directories of catalog-declared files
    under the container home, ordered outermost-first so nested paths survive.
    This mechanism is derived only from mount paths; it contains no harness
    identity or harness-named branching.
    """

    home = Path(CONTAINER_HOME)
    explicit_targets = {Path(mount.container_path) for mount in auth_mounts}
    parents: set[Path] = set()
    for mount in auth_mounts:
        container_path = Path(mount.container_path)
        parent = container_path.parent
        try:
            relative_parent = parent.relative_to(home)
        except ValueError:
            continue
        current = home
        for part in relative_parent.parts:
            current = current / part
            if current not in explicit_targets:
                parents.add(current)
    parents.discard(home)
    return [str(path) for path in sorted(parents, key=lambda item: (len(item.parts), str(item)))]


class AcpDockerRuntime:
    """Drive one ephemeral Docker container as an ACP stdio subprocess."""

    def __init__(
        self,
        *,
        job_log_root: str | Path = DEFAULT_JOB_LOG_ROOT,
        bootstrap_servers: list[str] | None = None,
        output_topic: str,
        fixture_mode: str = "success",
        spawn_startup_timeout_seconds: float | None = None,
        process_kill_wait_seconds: float | None = None,
        container_remove_timeout_seconds: float | None = None,
        transport_teardown_timeout_seconds: float | None = None,
        stderr_collect_timeout_seconds: float | None = None,
    ):
        self.job_log_root = Path(job_log_root)
        self.bootstrap_servers = list(bootstrap_servers or [])
        self.output_topic = output_topic
        self.fixture_mode = fixture_mode
        # Per-instance teardown budget. The module constants are the deployed
        # values; the keyword overrides exist only so focused unit tests can
        # shrink one bound at a time and mechanically assert boundedness.
        self.spawn_startup_timeout_seconds = (
            spawn_startup_timeout_seconds
            if spawn_startup_timeout_seconds is not None
            else SPAWN_STARTUP_TIMEOUT_SECONDS
        )
        self.process_kill_wait_seconds = (
            process_kill_wait_seconds
            if process_kill_wait_seconds is not None
            else PROCESS_KILL_WAIT_SECONDS
        )
        self.container_remove_timeout_seconds = (
            container_remove_timeout_seconds
            if container_remove_timeout_seconds is not None
            else CONTAINER_REMOVE_TIMEOUT_SECONDS
        )
        self.transport_teardown_timeout_seconds = (
            transport_teardown_timeout_seconds
            if transport_teardown_timeout_seconds is not None
            else TRANSPORT_TEARDOWN_TIMEOUT_SECONDS
        )
        self.stderr_collect_timeout_seconds = (
            stderr_collect_timeout_seconds
            if stderr_collect_timeout_seconds is not None
            else STDERR_COLLECT_TIMEOUT_SECONDS
        )

    def _image_preflight(self, actor: ActorEntry) -> dict[str, Any]:
        """Verify the pinned actor image locally; rebuild at most once per job.

        Returns structured evidence recorded into the job log on every path:
        the initial inspection, the rebuild decision, the rebuild outcome
        evidence when attempted, and the final post-rebuild inspection. The
        rebuild is exactly one bounded invocation of the repository-owned
        pinned script — never a loop, never a pull, never an external
        registry substitute.
        """

        evidence: dict[str, Any] = {
            "image": actor.runtime.image,
            "initial_inspection_present": None,
            "rebuild": None,
            "post_rebuild_inspection_present": None,
        }
        if image_present_locally(actor.runtime.image):
            evidence["initial_inspection_present"] = True
            evidence["image_present"] = True
            return evidence
        evidence["initial_inspection_present"] = False
        script = resolve_actor_build_script(actor)
        if script is None:
            evidence["rebuild"] = None
            evidence["image_present"] = False
            return evidence
        rebuild = rebuild_actor_image(actor, script)
        evidence["rebuild"] = rebuild
        evidence["post_rebuild_inspection_present"] = image_present_locally(actor.runtime.image)
        evidence["image_present"] = bool(evidence["post_rebuild_inspection_present"])
        return evidence

    def _host_mappings(self) -> list[str]:
        """Map bootstrap hostnames into containers using host-side resolution.

        Kafka clients reconnect to advertised listener hostnames after bootstrap.
        Passing the resolved host address through ``--add-host`` keeps the broker
        hostname stable inside an otherwise isolated bridge-network container.
        Resolution failure is not hidden; Docker simply runs without that optional
        mapping and the job outcome will visibly fail.
        """

        mappings: list[str] = []
        seen: set[str] = set()
        for server in self.bootstrap_servers:
            host = server.rsplit(":", 1)[0].strip("[]")
            if not host or host in seen or host.replace(".", "").isdigit():
                continue
            seen.add(host)
            try:
                address = socket.gethostbyname(host)
            except OSError:
                continue
            mappings.append(f"{host}:{address}")
        return mappings

    def docker_args(
        self,
        actor: ActorEntry,
        job_id: str = "unassigned",
        *,
        delivery: DeliveryContext | None = None,
        mediator_url: str | None = None,
    ) -> list[str]:
        spec = actor.runtime
        args = [
            "run",
            "--rm",
            "-i",
            "--init",
            "--name",
            f"ai-factory-job-{job_id}",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--network",
            "bridge",
            "--cpus",
            spec.cpu_limit,
            "--memory",
            spec.memory_limit,
            "--pids-limit",
            str(spec.pids_limit),
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=16m",
        ]
        if delivery is None:
            for mapping in self._host_mappings():
                args.extend(["--add-host", mapping])
            args.extend(
                [
                    "-e",
                    "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=" + ",".join(self.bootstrap_servers),
                    "-e",
                    "AI_FACTORY_OUTPUT_TOPIC=" + self.output_topic,
                    "-e",
                    "AI_FACTORY_ECHO_ACTOR_URN=" + actor.actor_urn,
                ]
            )
        else:
            # Git-enabled lifecycle jobs: no broker configuration ever enters
            # the container. The credential-free workdir is mounted read-write
            # at the documented container path. Authentication material is
            # injected generically from catalog-declared host locations as
            # read-only bind mounts, never copied and never baked into images.
            # The only host service exposed is the per-job mediated help
            # endpoint.
            args.extend(
                [
                    "--add-host",
                    "host.docker.internal:host-gateway",
                    "--tmpfs",
                    f"{CONTAINER_HOME}:rw,exec,nosuid,size=256m,uid={os.getuid()},gid={os.getgid()}",
                    "-v",
                    f"{delivery.workdir}:{CONTAINER_WORKDIR}:rw",
                    "-e",
                    f"HOME={CONTAINER_HOME}",
                ]
            )
            for parent_dir in _home_scoped_auth_parent_dirs(spec.auth_mounts):
                args.extend(
                    [
                        "--tmpfs",
                        f"{parent_dir}:rw,exec,nosuid,size=32m,uid={os.getuid()},gid={os.getgid()}",
                    ]
                )
            for env_name, env_value in spec.environment:
                args.extend(["-e", f"{env_name}={env_value}"])
            for mount in spec.auth_mounts:
                host_path = Path(mount.host_path).expanduser()
                if not host_path.exists():
                    raise RuntimeError(
                        f"catalog-declared auth material not found at {host_path}; "
                        "the harness cannot start unauthenticated — failing closed"
                    )
                args.extend(["-v", f"{host_path}:{mount.container_path}:ro"])
            if mediator_url:
                args.extend(["-e", f"AI_FACTORY_MEDIATOR_URL={mediator_url}"])
        args.extend([spec.image, *spec.command])
        return args

    def _remove_job_container(self, job_id: str) -> dict[str, Any]:
        """Force-remove only the uniquely named job container, bounded in time.

        ``docker rm -f`` semantics are exactly the pre-existing timeout-path
        cleanup: one disposable container named for this job, never any other
        workload. The subprocess call carries an explicit timeout so even a
        wedged docker CLI cannot hold the failure path.
        """

        container_name = f"ai-factory-job-{job_id}"
        try:
            cleanup = subprocess.run(
                ["docker", "rm", "-f", container_name],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=self.container_remove_timeout_seconds,
                check=False,
            )
            return {
                "returncode": cleanup.returncode,
                "stdout": cleanup.stdout.strip(),
                "stderr": cleanup.stderr.strip(),
            }
        except Exception as error:
            return {"error": f"{type(error).__name__}: {error}"}

    async def _force_teardown_failed_job(self, process: Any, job_id: str) -> dict[str, Any]:
        """Kill-first teardown for a failed or timed-out job; every step bounded.

        This ordering IS the fix for the teardown-ordering deadlock. The
        library's graceful connection close waits for the transport receive
        loop to observe stdio EOF, and that EOF only happens when the child
        process dies; the library's own subprocess kill runs only AFTER the
        graceful close returns. A timed-out agent that is mid-turn, holds
        stdout open, and never observes stdin EOF therefore deadlocks both
        steps against each other forever (the 2026-12-28 forensic case:
        5.5 hours of silent dispatcher wedge). Killing the client process and
        removing the uniquely named job container BEFORE the graceful close
        breaks the circular wait: the pipes reach EOF, the receive loop ends,
        the close completes, and the bounded outer teardown unwinds.

        Only process/container destruction happens here. Everything already
        captured (checkpoint stages, protocol result when present) was
        persisted before this point and is preserved untouched.
        """

        kill_error: str | None = None
        if process is not None:
            try:
                if getattr(process, "returncode", None) is None:
                    process.kill()
            except (ProcessLookupError, OSError):
                pass
            except Exception as error:
                # A kill failure must never skip the container removal below:
                # removal is the authoritative cleanup, the kill is best
                # effort. The anomaly is recorded instead of hidden.
                kill_error = f"{type(error).__name__}: {error}"
        cleanup_result = self._remove_job_container(job_id)
        if kill_error is not None:
            cleanup_result["kill_error"] = kill_error
        if process is not None:
            wait = getattr(process, "wait", None)
            if callable(wait):
                try:
                    await asyncio.wait_for(wait(), timeout=self.process_kill_wait_seconds)
                except asyncio.TimeoutError:
                    pass
                except Exception:
                    pass
        return cleanup_result

    async def _run_async(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        job_id: str,
        *,
        delivery: DeliveryContext | None = None,
        mediator_url: str | None = None,
        checkpoint: JobCheckpointWriter | None = None,
        progress_callback: Any = None,
    ) -> dict[str, Any]:
        client = RecordingClient()
        protocol_messages: list[dict[str, Any]] = []
        raw_metadata_capture = RawAcpSessionMetadataCapture()

        def observer(event: Any) -> None:
            direction = getattr(event.direction, "value", str(event.direction))
            raw_metadata_capture.observe(str(direction), event.message)
            protocol_messages.append(
                {
                    "direction": str(event.direction),
                    "message": event.message,
                }
            )

        if delivery is not None:
            # MP-15: delivery/audit contexts carry their fully rendered prompt
            # (builder pitch prompt, correction prompt, or audit prompt). The
            # fallback keeps the MP-14 builder behavior for contexts built
            # before the field existed.
            prompt = getattr(delivery, "prompt", None) or build_prompt(
                pitch_text=str(triggering_event.get("data", {}).get("pitch_text", ""))
            )
        else:
            prompt = json.dumps(
                {
                    "instruction": "echo_fixture_completion",
                    "fixture_mode": self.fixture_mode,
                    "triggering_event": triggering_event,
                },
                ensure_ascii=True,
                sort_keys=True,
            )
        command = "docker"
        args = self.docker_args(actor, job_id, delivery=delivery, mediator_url=mediator_url)
        process = None
        protocol_result: dict[str, Any] = {}
        failure: str | None = None

        def current_usage_accounting() -> dict[str, Any]:
            return build_usage_accounting(protocol_result.get("usage"), client.session_updates)

        def write_checkpoint(stage: str, **fields: Any) -> None:
            if checkpoint is None:
                return
            payload = checkpoint_payload()
            payload.update(fields)
            checkpoint.write(stage, **payload)

        def checkpoint_payload() -> dict[str, Any]:
            # Transcript fields are the bounded tail only: recovery-critical
            # state (stage, error, exit code, docker command, session metadata,
            # usage accounting, counts) stays complete per update, while the
            # wire transcript — debugging evidence, not recovery state — is
            # mechanically capped so per-write cost is constant in session
            # length. The complete transcript is written exactly once into the
            # finalized job record on every outcome path.
            return {
                "outcome": "running",
                "exit_code": process.returncode if process is not None else None,
                "error": failure,
                "docker_command": [command, *args],
                "protocol_result": protocol_result,
                "acp_session_metadata": raw_metadata_capture.metadata(),
                "usage_accounting": _bounded_usage_accounting(current_usage_accounting()),
                "protocol_message_count": len(protocol_messages),
                "protocol_methods": [
                    str(message.get("message", {}).get("method", "response"))
                    for message in _bounded_transcript(protocol_messages)
                ],
                "protocol_exchanges": _bounded_transcript(protocol_messages),
                "protocol_exchanges_truncated": len(protocol_messages) > CHECKPOINT_TRANSCRIPT_TAIL_LIMIT,
                "session_updates": _bounded_transcript(client.session_updates),
                "session_update_count": len(client.session_updates),
                "session_updates_truncated": len(client.session_updates) > CHECKPOINT_TRANSCRIPT_TAIL_LIMIT,
                "permission_requests": _bounded_transcript(client.permission_requests),
                "permission_request_count": len(client.permission_requests),
                "prompt_sha256": __import__("hashlib").sha256(prompt.encode("utf-8")).hexdigest(),
            }

        write_checkpoint("acp-spawn-prepared")

        def on_session_progress() -> None:
            write_checkpoint("acp-session-progress")
            if progress_callback is not None:
                try:
                    progress_callback()
                except Exception:
                    # Liveness reporting must never perturb the job itself.
                    pass

        client.checkpoint_callback = on_session_progress
        stderr_task: asyncio.Task[str] | None = None
        stderr_text = ""
        timed_out = False
        cleanup_result: dict[str, Any] | None = None
        transport_teardown_exceeded_bound = False

        # The transport context manager is entered and exited manually instead
        # of through ``async with``. That is the mechanical expression of the
        # teardown-ordering fix: the library's exit path runs the graceful
        # connection close before its own subprocess teardown and awaits
        # unbounded work in that close, so the runtime must (a) kill the client
        # process and remove the job container BEFORE the graceful close on
        # every failure path, and (b) bound the context exit itself so no
        # await on this path can ever park the dispatcher indefinitely.
        spawn_context: Any = None
        entered = False
        try:
            try:
                spawn_context = acp.spawn_agent_process(
                    client,
                    command,
                    *args,
                    transport_kwargs={"shutdown_timeout": ACP_SHUTDOWN_TIMEOUT_SECONDS},
                    observers=[observer],
                )
                connection, process = await asyncio.wait_for(
                    spawn_context.__aenter__(), timeout=self.spawn_startup_timeout_seconds
                )
                entered = True
                if process.stderr is not None:
                    async def read_stderr() -> str:
                        data = await process.stderr.read()
                        return data.decode("utf-8", errors="replace")
                    stderr_task = asyncio.create_task(read_stderr())

                async def drive_agent() -> dict[str, Any]:
                    nonlocal protocol_result
                    initialized = await connection.initialize(
                        protocol_version=acp.PROTOCOL_VERSION,
                        client_info=Implementation(name="ai-factory-dispatcher", version="mp1213-fixture"),
                    )
                    if delivery is not None:
                        from acp.schema import EnvVariable

                        pipe_env: list[Any] = []
                        if mediator_url:
                            pipe_env.append(EnvVariable(name="AI_FACTORY_MEDIATOR_URL", value=mediator_url))
                        mcp_servers: list[Any] = [
                            McpServerStdio(
                                name="factory-mediator",
                                command="python3",
                                args=[BUILDER_MCP_PIPE_PATH],
                                env=pipe_env,
                            )
                        ]
                        session = await connection.new_session(cwd=CONTAINER_WORKDIR, mcp_servers=mcp_servers)
                    else:
                        session = await connection.new_session(cwd="/", mcp_servers=[])
                    response = await connection.prompt(
                        session_id=session.session_id,
                        prompt=[TextContentBlock(text=prompt)],
                    )
                    captured = {
                        "protocol_version": initialized.protocol_version,
                        "session_id": session.session_id,
                        "stop_reason": response.stop_reason,
                        "usage": acp_json_value(response.usage),
                    }
                    # MP-21 durability ordering: the completed session result
                    # is persisted before the ACP transport teardown path is
                    # entered. A teardown escalate/kill after this line can
                    # destroy the process, but it cannot destroy the evidence
                    # that the session completed or the usage already measured.
                    protocol_result = captured
                    write_checkpoint("acp-session-captured", protocol_result=captured)
                    return captured

                try:
                    protocol_result = await asyncio.wait_for(
                        drive_agent(), timeout=actor.runtime.timeout_seconds
                    )
                except asyncio.TimeoutError:
                    timed_out = True
                    failure = f"job exceeded timeout_seconds={actor.runtime.timeout_seconds}"
                    # Operator hotfix (journal 20261229T011000Z): kill the client process before
                    # the transport context exit breaks the conn.close()/process-death circular wait.
                    # MP-31 lands the proper factory-native fix with regression coverage.
                    try:
                        if process is not None and process.returncode is None:
                            process.kill()
                    except Exception:
                        pass
                except Exception as error:
                    failure = f"ACP/container interaction failed: {type(error).__name__}: {error}"
                if protocol_result:
                    write_checkpoint("acp-session-result-retained", protocol_result=protocol_result)
                else:
                    write_checkpoint("acp-session-incomplete", error=failure)
                if failure is not None:
                    # Kill-first teardown on every failure path. The failed or
                    # timed-out agent is presumed unresponsive (mid-turn, pipe
                    # held open, stdin EOF never observed); destroying the
                    # client process and the job container here is what lets
                    # the graceful close below complete at all. Success paths
                    # never enter this branch, so their teardown semantics
                    # are exactly as before.
                    cleanup_result = await self._force_teardown_failed_job(process, job_id)
            finally:
                if entered:
                    try:
                        await asyncio.wait_for(
                            spawn_context.__aexit__(None, None, None),
                            timeout=self.transport_teardown_timeout_seconds,
                        )
                    except asyncio.TimeoutError:
                        transport_teardown_exceeded_bound = True
                        failure = failure or (
                            "ACP transport teardown exceeded the bounded teardown budget; "
                            "the job container was already force-removed and the captured "
                            "evidence is retained"
                        )
                    except Exception as error:
                        failure = failure or f"ACP transport teardown failed: {type(error).__name__}: {error}"
        except Exception as error:
            failure = failure or f"container spawn failed: {type(error).__name__}: {error}"

        write_checkpoint(
            "acp-transport-teardown-returned",
            error=failure,
            transport_teardown_exceeded_bound=transport_teardown_exceeded_bound,
        )

        # The agent normally remains alive after returning its prompt response;
        # closing stdin in the transport context is what lets it exit. Wait for
        # process termination first, then collect stderr through EOF instead of
        # discarding still-open pipe contents as empty output.
        if stderr_task is not None:
            try:
                stderr_text = await asyncio.wait_for(
                    stderr_task, timeout=self.stderr_collect_timeout_seconds
                )
            except Exception:
                stderr_task.cancel()
                stderr_text = ""

        exit_code = process.returncode if process is not None else None
        session_completed = bool(protocol_result.get("stop_reason"))
        post_completion_teardown_death = bool(session_completed and exit_code not in (None, 0))
        # A timed-out agent may be blocked in user code and therefore never
        # observe stdin EOF. Likewise, when the ACP transport kills the
        # attached docker client after a completed session, the daemon-side
        # container can outlive that client. The attached client exiting is
        # not evidence that the uniquely named job container stopped, so
        # explicitly remove only that container. This is not broad Docker
        # mutation and it never touches unrelated workloads.
        #
        # On the timeout path the container was already force-removed by the
        # kill-first teardown before the graceful close; removal is retried
        # here only when that first attempt did not succeed (for example a
        # not-yet-created container racing the removal). The success-path
        # post-completion teardown-death removal is unchanged: exactly one
        # attempt, after the transport returned.
        if timed_out:
            if cleanup_result is None or cleanup_result.get("returncode") != 0:
                cleanup_result = self._remove_job_container(job_id)
        elif post_completion_teardown_death and cleanup_result is None:
            cleanup_result = self._remove_job_container(job_id)
        if timed_out and cleanup_result is not None and cleanup_result.get("returncode") == 0:
            exit_code = None
        teardown_death_after_completion = post_completion_teardown_death
        if timed_out:
            outcome = "timeout"
        elif session_completed and failure is None:
            # Completion durability semantic: once prompt response/usage have
            # been captured, teardown process death is evidence about teardown,
            # not evidence that the completed session failed. This specifically
            # covers the ACP transport terminate/kill escalation measured in
            # MP-20 while preserving the truthful exit code in the job record.
            outcome = "exited"
        elif failure is not None and exit_code in (None, 0):
            outcome = "protocol-error"
        elif exit_code != 0:
            outcome = "exit-error"
            failure = failure or f"container exited with status {exit_code}"
        elif failure is not None:
            outcome = "protocol-error"
        else:
            outcome = "exited"

        usage_accounting = build_usage_accounting(
            protocol_result.get("usage"), client.session_updates
        )

        return {
            "job_id": job_id,
            "outcome": outcome,
            "exit_code": exit_code,
            "error": failure,
            "docker_command": [command, *args],
            "protocol_result": protocol_result,
            "acp_session_metadata": raw_metadata_capture.metadata(),
            "usage_accounting": usage_accounting,
            "protocol_message_count": len(protocol_messages),
            "protocol_methods": [
                str(message.get("message", {}).get("method", "response"))
                for message in protocol_messages
            ],
            "protocol_exchanges": protocol_messages,
            "session_updates": client.session_updates,
            "permission_requests": client.permission_requests,
            "container_stderr": stderr_text,
            "timeout_container_cleanup": cleanup_result,
            "transport_teardown_exceeded_bound": transport_teardown_exceeded_bound,
            "session_completed": session_completed,
            "teardown_death_after_completion": teardown_death_after_completion,
            "prompt_sha256": __import__("hashlib").sha256(prompt.encode("utf-8")).hexdigest(),
        }

    def run_job(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
        delivery: DeliveryContext | None = None,
        mediator_url: str | None = None,
        job_id: str | None = None,
        progress_callback: Any = None,
    ) -> JobResult:
        """Run exactly one ephemeral job and retain a structured local JSON log."""

        event_key = str(triggering_event["id"])
        if job_id is None:
            job_id = f"{event_key}-attempt-{attempt}-{uuid.uuid4().hex[:8]}"
        started = time.time()
        self.job_log_root.mkdir(parents=True, exist_ok=True)
        log_path = self.job_log_root / f"{job_id}.json"
        checkpoint = JobCheckpointWriter(
            log_path.with_suffix(".checkpoint.json"),
            job_id=job_id,
            actor=actor,
            triggering_event_id=event_key,
            attempt=attempt,
            redact=delivery is not None,
            auth_mounts=actor.runtime.auth_mounts,
        )
        # Self-healing image pre-flight (image-prune incident fix). The
        # pinned image is verified locally BEFORE any launch is attempted:
        # a missing image means the container could never start, so the
        # launch is never attempted. If the actor's repository-owned pinned
        # build script exists, exactly one bounded rebuild is executed per
        # job; the image is re-inspected afterwards. Anything short of a
        # locally present image fails the job fast with the distinct
        # image-missing outcome instead of three doomed launches
        # dying as generic ACP connection errors. No external registry pull
        # ever happens here: recovery is regeneration from the pinned
        # repository script only.
        preflight = self._image_preflight(actor)
        if not preflight["image_present"]:
            failure = image_missing_failure_reason(actor, preflight)
            finished = time.time()
            details = {
                "job_id": job_id,
                "outcome": _IMAGE_MISSING_OUTCOME,
                "exit_code": None,
                "error": failure,
                "image_preflight": preflight,
                "docker_command": None,
                "protocol_result": {},
                "acp_session_metadata": None,
                "usage_accounting": build_usage_accounting(None, []),
                "protocol_message_count": 0,
                "protocol_methods": [],
                "protocol_exchanges": [],
                "session_updates": [],
                "permission_requests": [],
                "container_stderr": "",
                "timeout_container_cleanup": None,
                "transport_teardown_exceeded_bound": False,
                "session_completed": False,
                "teardown_death_after_completion": False,
                "prompt_sha256": None,
            }
            details.update(
                {
                    "schema_version": 1,
                    "actor_catalog_identity": actor.catalog_identity,
                    "actor_identity": actor.actor_urn,
                    "triggering_event_id": event_key,
                    "attempt": attempt,
                    "started_at_unix": started,
                    "finished_at_unix": finished,
                    "duration_seconds": finished - started,
                    "resource_limits": {
                        "cpus": actor.runtime.cpu_limit,
                        "memory": actor.runtime.memory_limit,
                        "pids": actor.runtime.pids_limit,
                        "timeout_seconds": actor.runtime.timeout_seconds,
                    },
                }
            )
            write_json_atomic(log_path, details, redact=delivery is not None, auth_mounts=actor.runtime.auth_mounts)
            checkpoint.write("image-preflight-failed", **details)
            return JobResult(
                job_id=job_id,
                outcome=_IMAGE_MISSING_OUTCOME,
                exit_code=None,
                error=failure,
                log_path=log_path,
                started_at=started,
                finished_at=finished,
            )
        # Model-capacity preflight (model-incapacity incident fix, builder
        # chain 1c613320 on 2027-01-01): the image being present proves the
        # container can launch, not that the deployed provider endpoint and
        # model are actually serving. Before any container burns minutes of
        # bounded job time, exactly one lightweight host-side probe (one
        # token requested) validates the same OpenAI-compatible endpoint,
        # model, and credential material the actor job would use. The probe
        # is skipped entirely for actors without a provider mount (echo
        # fixture); the credential is never logged or persisted. A failed
        # probe aborts this launch attempt with the distinct
        # model-probe-failed outcome; attempt accounting and probe backoff
        # policy belong to the dispatcher, which never consumes the bounded
        # attempt budget on this outcome.
        model_probe = probe_model_capacity(actor)
        if not model_probe.get("ok"):
            failure = f"model probe failed: {model_probe.get('error', 'unknown probe failure')}"
            finished = time.time()
            details = {
                "job_id": job_id,
                "outcome": _MODEL_PROBE_FAILED_OUTCOME,
                "exit_code": None,
                "error": failure,
                "image_preflight": preflight,
                "model_probe": model_probe,
                "docker_command": None,
                "protocol_result": {},
                "acp_session_metadata": None,
                "usage_accounting": build_usage_accounting(None, []),
                "protocol_message_count": 0,
                "protocol_methods": [],
                "protocol_exchanges": [],
                "session_updates": [],
                "permission_requests": [],
                "container_stderr": "",
                "timeout_container_cleanup": None,
                "transport_teardown_exceeded_bound": False,
                "session_completed": False,
                "teardown_death_after_completion": False,
                "prompt_sha256": None,
            }
            details.update(
                {
                    "schema_version": 1,
                    "actor_catalog_identity": actor.catalog_identity,
                    "actor_identity": actor.actor_urn,
                    "triggering_event_id": event_key,
                    "attempt": attempt,
                    "started_at_unix": started,
                    "finished_at_unix": finished,
                    "duration_seconds": finished - started,
                    "resource_limits": {
                        "cpus": actor.runtime.cpu_limit,
                        "memory": actor.runtime.memory_limit,
                        "pids": actor.runtime.pids_limit,
                        "timeout_seconds": actor.runtime.timeout_seconds,
                    },
                }
            )
            write_json_atomic(log_path, details, redact=delivery is not None, auth_mounts=actor.runtime.auth_mounts)
            checkpoint.write("model-probe-failed", **details)
            return JobResult(
                job_id=job_id,
                outcome=_MODEL_PROBE_FAILED_OUTCOME,
                exit_code=None,
                error=failure,
                log_path=log_path,
                started_at=started,
                finished_at=finished,
            )
        try:
            details = asyncio.run(
                self._run_async(
                    actor,
                    triggering_event,
                    job_id,
                    delivery=delivery,
                    mediator_url=mediator_url,
                    checkpoint=checkpoint,
                    progress_callback=progress_callback,
                )
            )
        except Exception as error:
            details = {
                "job_id": job_id,
                "outcome": "runtime-error",
                "exit_code": None,
                "error": f"runtime implementation failed: {type(error).__name__}: {error}",
                "protocol_exchanges": [],
                "session_updates": [],
                "acp_session_metadata": None,
                "usage_accounting": build_usage_accounting(None, []),
                "container_stderr": "",
            }
        finished = time.time()
        details["image_preflight"] = preflight
        details["model_probe"] = model_probe
        details.update(
            {
                "schema_version": 1,
                "actor_catalog_identity": actor.catalog_identity,
                "actor_identity": actor.actor_urn,
                "triggering_event_id": event_key,
                "attempt": attempt,
                "started_at_unix": started,
                "finished_at_unix": finished,
                "duration_seconds": finished - started,
                "resource_limits": {
                    "cpus": actor.runtime.cpu_limit,
                    "memory": actor.runtime.memory_limit,
                    "pids": actor.runtime.pids_limit,
                    "timeout_seconds": actor.runtime.timeout_seconds,
                },
            }
        )
        write_json_atomic(log_path, details, redact=delivery is not None, auth_mounts=actor.runtime.auth_mounts)
        # The final job record above is the one-time home of the complete wire
        # transcript (success and failure paths alike). The final checkpoint
        # write must not re-serialize it: the checkpoint contract keeps only
        # the bounded transcript tail, so this write stays constant-cost even
        # after thousands of session updates.
        final_checkpoint_fields = dict(details)
        for transcript_field in ("protocol_exchanges", "session_updates", "permission_requests"):
            entries = final_checkpoint_fields.get(transcript_field)
            if isinstance(entries, list):
                final_checkpoint_fields[transcript_field] = _bounded_transcript(entries)
        methods = final_checkpoint_fields.get("protocol_methods")
        if isinstance(methods, list) and len(methods) > CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:
            final_checkpoint_fields["protocol_methods"] = methods[-CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:]
        accounting = final_checkpoint_fields.get("usage_accounting")
        if isinstance(accounting, dict):
            final_checkpoint_fields["usage_accounting"] = _bounded_usage_accounting(accounting)
        checkpoint.write("host-runtime-finalized", **final_checkpoint_fields)
        return JobResult(
            job_id=job_id,
            outcome=str(details["outcome"]),
            exit_code=details.get("exit_code"),
            error=details.get("error"),
            log_path=log_path,
            started_at=started,
            finished_at=finished,
            session_completed=bool(details.get("session_completed")),
            acp_session_metadata=details.get("acp_session_metadata") if isinstance(details.get("acp_session_metadata"), dict) else None,
        )
