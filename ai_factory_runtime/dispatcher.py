"""Persistent one-job-at-a-time actor dispatcher."""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from confluent_kafka import Consumer, KafkaError, TopicPartition

from ai_factory_events import Contract, EventPublisher, construct_event, validate_event
from ai_factory_events.consumption import replay_events
from ai_factory_events.publishing import FACTORY_EVENTS_TOPIC, SMOKE_TOPIC
from ai_factory_github import (
    CHECK_STATE_FAIL,
    CHECK_STATE_PASS,
    AdapterError,
    MergeConflictError,
    PolicyViolationError,
    SecretUnavailableError,
    close_pr,
    comment_on_pr,
    fetch_check_failure_output,
    find_open_pr,
    find_pr_for_branch,
    load_pat_secret,
    merge_pr,
    read_check_states,
    read_open_pr_state,
)
from ai_factory_runtime.audit import (
    MAX_IMPLEMENTATION_RUNS,
    MAX_MERGE_CONFLICT_IMPLEMENTATION_RUNS,
    MAX_MERGE_CONFLICT_REDISPATCHES,
    VERDICT_FILENAME,
    AuditContext,
    AuditError,
    audit_context_checkpoint,
    audit_context_from_checkpoint,
    cleanup_audit_input,
    prepare_audit_input,
    read_verdict_artifact,
    resolve_implementation_chain,
    validate_verdict_artifact,
)
from ai_factory_runtime.catalog import ActorCatalog, ActorEntry, load_actor_catalog
from ai_factory_runtime.causal_truth import CausalTruth
from ai_factory_runtime.delivery import (
    DeliveryContext,
    DeliveryError,
    NonDeliveryError,
    attempt_mechanical_reconciliation,
    cleanup_delivery,
    delivery_context_checkpoint,
    delivery_context_from_checkpoint,
    finalize_delivery,
    prepare_delivery,
)
from ai_factory_runtime.gatekeeper import (
    INTAKE_VERDICT_RECORDED,
    PITCH_APPROVED,
    VERDICT_FILENAME as GATEKEEPER_VERDICT_FILENAME,
    GatekeeperError,
    build_pitch_text_from_submission,
    cleanup_gatekeeper_input,
    feedback_for_hard_failures,
    gatekeeper_context_checkpoint,
    gatekeeper_context_from_checkpoint,
    prepare_gatekeeper_input,
    read_verdict_artifact as read_gatekeeper_verdict_artifact,
    validate_verdict_artifact as validate_gatekeeper_verdict_artifact,
)
from ai_factory_runtime.heartbeat import HeartbeatEmitter
from ai_factory_runtime.lifecycle import LIFECYCLE_HANDLERS, lifecycle_name_for
from ai_factory_runtime.lifecycle_builder import run_builder_lifecycle
from ai_factory_runtime.lifecycle_gatekeeper import publish_gatekeeper_completion, run_gatekeeper_lifecycle, write_gatekeeper_success_result
from ai_factory_runtime.lifecycle_audit import run_audit_lifecycle
from ai_factory_runtime.lifecycle_merger import finalize_merger_record, run_merger_lifecycle
from ai_factory_runtime.mediator import HelpRequestMediator
from ai_factory_runtime.merger import (
    MERGEABILITY_ABSENT_PR,
    MERGEABILITY_CLEAN,
    MERGEABILITY_CONFLICT,
    MERGEABILITY_UNKNOWN,
    MERGER_MAX_RECHECKS,
    MERGER_RECHECK_BACKOFF_SECONDS,
    MERGE_VERDICT_FILENAME,
    MergerError,
    cleanup_merger_input,
    classify_open_pr_mergeability,
    find_already_integrated_merge,
    count_merge_conflict_redispatches,
    merger_context_checkpoint,
    merger_context_from_checkpoint,
    prepare_merger_input,
    read_merge_verdict_artifact,
    render_merge_conflict_findings,
    validate_merge_verdict_artifact,
    verify_pass_correlation,
)
from ai_factory_runtime.routing import RoutingBlockError, parse_routing_block
from ai_factory_runtime.runtime import AcpDockerRuntime, JobResult, check_docker_available, write_json_atomic
from ai_factory_runtime.model_probe import PROBE_ESCALATION_REASON
from ai_factory_runtime.runtime import _MODEL_PROBE_FAILED_OUTCOME as MODEL_PROBE_FAILED_OUTCOME
from ai_factory_runtime.store import DispatcherStore, normalize_event_id, same_uuid
from ai_factory_events.cancellation import (
    CANCELLATION_APPLIED_TYPE,
    CANCELLATION_REQUESTED_TYPE,
    cancellation_for_event,
    collect_cancellations,
)

DISPATCHER_SOURCE = "urn:ai-factory:producer:actor-dispatcher"
DISPATCHER_ACTOR = "urn:ai-factory:actor:dispatcher"
RUNTIME_SOURCE = "urn:ai-factory:producer:actor-runtime"
INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED = "ai_factory.human_intervention.resolved.v1"
#: Bounded model-probe hold backoff progression (seconds): 60, then 300,
#: then 900. Probe wait time never consumes the bounded actor attempt
#: budget; after the third failed probe cycle the dispatcher escalates to a
#: human with the distinct ``model probe failed`` reason as evidence of
#: provider/model incapacity.
PROBE_BACKOFF_SECONDS: tuple[float, ...] = (60.0, 300.0, 900.0)
IMPLEMENTATION_COMPLETED_V1 = "ai_factory.implementation.completed.v1"
AUDIT_COMPLETED_V1 = "ai_factory.audit.completed.v1"
MERGE_COMPLETED_V1 = "ai_factory.merge.completed.v1"
IMPLEMENTATION_COMPLETED_V2 = "ai_factory.implementation.completed.v2"
AUDIT_COMPLETED_V2 = "ai_factory.audit.completed.v2"
MERGE_COMPLETED_V2 = "ai_factory.merge.completed.v2"
MERGE_RECONCILIATION_RECORDED = "ai_factory.merge.reconciliation_recorded.v1"
# MP-24 emission contract: newly produced completion facts use the additive
# v2 payload contract so raw ACP session metadata has a versioned home.  v1
# remains accepted everywhere for historical and externally produced facts.
IMPLEMENTATION_COMPLETED = IMPLEMENTATION_COMPLETED_V2
AUDIT_COMPLETED = AUDIT_COMPLETED_V2
MERGE_COMPLETED = MERGE_COMPLETED_V2
IMPLEMENTATION_COMPLETED_TYPES = frozenset({IMPLEMENTATION_COMPLETED_V1, IMPLEMENTATION_COMPLETED_V2})
AUDIT_COMPLETED_TYPES = frozenset({AUDIT_COMPLETED_V1, AUDIT_COMPLETED_V2})
MERGE_COMPLETED_TYPES = frozenset({MERGE_COMPLETED_V1, MERGE_COMPLETED_V2})
INTAKE_VERDICT_TYPES = frozenset({INTAKE_VERDICT_RECORDED})
ALLOWED_DISPATCH_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC})
# Caused facts that prove a trigger has already been processed. The bus itself
# is the cross-restart, cross-consumer-group dedup witness; the local store is
# retry scheduling state, not the only idempotence boundary.
CAUSED_OUTPUT_FACT_TYPES = frozenset(
    {INTERVENTION_REQUESTED, PITCH_APPROVED}
    | IMPLEMENTATION_COMPLETED_TYPES
    | AUDIT_COMPLETED_TYPES
    | MERGE_COMPLETED_TYPES
    | INTAKE_VERDICT_TYPES
)
GENERATION_BOUNDARY_UNSET = object()


class _LazyPublisherProxy:
    """Resolve the owning dispatcher's publisher lazily at publish time.

    The real EventPublisher is constructed on first use; binding it lazily
    keeps offline unit tests (which never reach a publish) free of broker
    configuration while production dispatchers publish through the exact
    same SDK path as every other dispatcher fact.
    """

    def __init__(self, dispatcher: Any) -> None:
        self._dispatcher = dispatcher

    def publish(self, event: dict[str, Any]) -> Any:
        return self._dispatcher.publisher.publish(event)


class DispatcherError(RuntimeError):
    """Visible dispatcher failure. Startup/operation fails closed rather than pretending health."""


CANCELLATION_APPLIED_V2_TYPE = "ai_factory.work_cancellation.applied.v2"


def cleanup_cancelled_chain_pull_request(
    cancellation: dict[str, Any], chain_documents: list[dict[str, Any]]
) -> dict[str, Any]:
    """Close or comment the delivery PR causally linked to a cancelled chain.

    Module-level seam over the credentialed adapter so offline tests can
    substitute in-memory doubles. ``chain_documents`` must already be scoped
    to the cancelled chain's causal cone by the caller; when the GitHub
    credential is unavailable the cleanup degrades to a truthful
    ``commented``-impossible record (the terminal applied fact is never
    suppressed and never lies) — recorded as ``failed`` only when a PR
    verifiably exists but no adapter action succeeded, otherwise the
    none-existed/closed/commented outcome of whatever could be truthfully
    determined without the credential is impossible, so the honest record is
    ``failed`` only when the secret is unavailable AND delivery witnesses
    exist. Never raises.
    """

    from ai_factory_runtime.cancellation_pr import cleanup_chain_delivery_pr, find_chain_delivery_prs

    deliveries = find_chain_delivery_prs(
        chain_documents, implementation_completed_types=IMPLEMENTATION_COMPLETED_TYPES
    )
    work_id = str(cancellation.get("data", {}).get("work_id", ""))
    cancellation_id = str(cancellation.get("id", ""))
    try:
        secret = load_pat_secret()
    except Exception as error:
        if not deliveries:
            return {
                "action": "none-existed",
                "detail": (
                    f"No delivery pull request existed for the cancelled chain; nothing to "
                    f"clean up for cancellation fact {cancellation_id} (work {work_id})."
                ),
            }
        delivery = deliveries[-1]
        return {
            "action": "failed",
            "detail": (
                f"The cancelled chain delivered branch {delivery['branch']} in "
                f"{delivery['repository']}, but the GitHub credential is unavailable "
                f"({type(error).__name__}); the delivery pull request could neither be "
                f"closed nor commented for cancellation fact {cancellation_id} (work "
                f"{work_id}). The operator must wind down the thread by hand."
            ),
            "repository": delivery["repository"],
            "branch": delivery["branch"],
        }
    try:
        return cleanup_chain_delivery_pr(
            cancellation,
            chain_documents,
            secret=secret,
            implementation_completed_types=IMPLEMENTATION_COMPLETED_TYPES,
            find_open_pr_fn=find_open_pr,
            close_pr_fn=close_pr,
            comment_on_pr_fn=comment_on_pr,
        )
    except Exception as error:
        # Defensive only: cleanup_chain_delivery_pr already degrades every
        # adapter failure internally. An unexpected failure here must still
        # never suppress the terminal applied fact.
        detail = {
            "action": "failed",
            "detail": (
                f"Delivery pull request cleanup for cancellation fact {cancellation_id} "
                f"(work {work_id}) failed unexpectedly ({type(error).__name__}); the "
                f"operator must inspect and wind down any delivery thread by hand."
            ),
        }
        if deliveries:
            detail["repository"] = deliveries[-1]["repository"]
            detail["branch"] = deliveries[-1]["branch"]
        return detail


def find_pr_for_merge_recovery(*, repo: str, branch: str, secret: Any) -> dict[str, Any] | None:
    """Read PR state for merge execution with open-first compatibility.

    The normal mutation path still starts from the open-PR lookup. Only when
    no open PR exists do we perform the all-state terminality read; this keeps
    the recovery semantics live-GitHub grounded without weakening the normal
    pre-merge interface.
    """

    open_pr = find_open_pr(repo=repo, branch=branch, secret=secret)
    if open_pr is not None:
        open_pr = dict(open_pr)
        open_pr.setdefault("state", "open")
        return open_pr
    return find_pr_for_branch(repo=repo, branch=branch, secret=secret)


def job_execution_succeeded(result: JobResult) -> bool:
    """Logical job success independent of post-completion teardown death.

    MP-21 durability semantics: a nonzero/signalled container exit after the
    ACP prompt response has been captured is teardown evidence, not session
    failure. Before capture, exit code zero remains mandatory.
    """

    return result.outcome == "exited" and (result.exit_code == 0 or result.session_completed)


def _gatekeeper_uncertainty_intervention_ids(documents: list[dict[str, Any]], submission_id: str) -> set[str]:
    """Normalized ids of the subject-idempotent uncertainty interventions for one submission."""

    uncertainty_subject = f"gatekeeper-uncertainty/{submission_id}"
    intervention_ids: set[str] = set()
    for document in documents:
        if not isinstance(document, dict):
            continue
        if document.get("type") == INTERVENTION_REQUESTED and document.get("subject") == uncertainty_subject:
            intervention_id = document.get("id")
            if isinstance(intervention_id, str):
                try:
                    intervention_ids.add(normalize_event_id(intervention_id))
                except (ValueError, TypeError, AttributeError):
                    continue
    return intervention_ids


def _is_gatekeeper_uncertainty_resolution(document: dict[str, Any], intervention_ids: set[str]) -> bool:
    if document.get("type") != INTERVENTION_RESOLVED:
        return False
    causation = document.get("causationid")
    if not isinstance(causation, str):
        return False
    try:
        return normalize_event_id(causation) in intervention_ids
    except (ValueError, TypeError, AttributeError):
        return False


def select_gatekeeper_redispatch_boundary(
    documents: list[dict[str, Any]],
    submission_id: str,
    expected_types: set[str],
) -> str | None:
    """Select the resolution event that opened the current gatekeeper generation.

    Generation zero (before any human-approved redispatch) has boundary
    ``None``. The first resolution ordered after an unresolved uncertain
    verdict supersedes that verdict and opens the next generation; its event id
    is the durable causal boundary of every execution/checkpoint belonging to
    that generation. Additional resolutions observed while the generation is
    still waiting for its next uncertain verdict do not rekey it: they cannot
    supersede a verdict that does not exist yet. When the next uncertain
    verdict arrives, the generation becomes active again and a later resolution
    may open the following generation.

    This is the same ordering discipline as
    :func:`select_effective_gatekeeper_verdict`, projected to a recovery key.
    It lets checkpoint recovery distinguish a completed artifact of the current
    generation from an artifact whose judgment a human has already superseded.
    """

    intervention_ids = _gatekeeper_uncertainty_intervention_ids(documents, submission_id)
    active_unresolved_uncertain = False
    boundary: str | None = None
    for document in documents:
        if not isinstance(document, dict):
            continue
        if document.get("type") in expected_types:
            causation = document.get("causationid")
            if (
                isinstance(causation, str)
                and same_uuid(causation, submission_id)
                and document.get("data", {}).get("verdict") == "uncertain"
                and not active_unresolved_uncertain
            ):
                # Duplicate uncertain writes inside one unresolved generation do
                # not open a new generation; the first one remains the active
                # judgment until a resolution supersedes it.
                active_unresolved_uncertain = True
            continue
        if active_unresolved_uncertain and _is_gatekeeper_uncertainty_resolution(document, intervention_ids):
            resolution_id = document.get("id")
            if isinstance(resolution_id, str):
                try:
                    boundary = normalize_event_id(resolution_id)
                except (ValueError, TypeError, AttributeError):
                    boundary = resolution_id
            else:
                boundary = None
            active_unresolved_uncertain = False
    return boundary


def same_optional_event_id(left: Any, right: Any) -> bool:
    """Compare nullable generation-boundary event ids without type confusion."""

    if left is None or right is None:
        return left is None and right is None
    return isinstance(left, str) and isinstance(right, str) and same_uuid(left, right)


def select_effective_gatekeeper_verdict(
    documents: list[dict[str, Any]],
    submission_id: str,
    expected_types: set[str],
) -> dict[str, Any] | None:
    """Select the verdict fact that is the effective terminal judgment for one intake submission.

    Verdict types differ in terminality:

    - ``buildable``/``not-buildable`` verdicts are terminal outcomes of the
      gatekeeper judgment. Once any of them is bus reality, re-execution is
      never legitimate recovery: reconciliation folds the first such verdict
      in bus order into outcome application.
    - ``uncertain`` verdicts are terminal only while no human has ordered
      redispatch. The uncertainty intervention offers exactly the resolution
      "provide guidance and approve re-dispatch of the original submission".
      The resolution machinery treats an applied resolution as redispatch of
      the original trigger, so a resolution fact caused by the submission's
      uncertainty intervention and appearing AFTER the uncertain verdict in
      bus order supersedes that verdict: the human explicitly ordered a fresh
      judgment and reconciliation must not short-circuit it. An uncertain
      verdict without any later resolution (for example an ambiguously
      published write retried before outcome application) remains effective
      and reconciles without re-execution.

    Bus order is the causal witness: intervention facts for one submission are
    subject-idempotent (``gatekeeper-uncertainty/<submission-id>``), so repeat
    uncertainty generations can share one intervention fact and only ordering
    distinguishes which resolution supersedes which verdict generation. The
    first non-superseded verdict in bus order is returned, matching plain
    first-match scan semantics whenever no supersession exists.
    """

    verdict_positions: list[tuple[int, dict[str, Any]]] = []
    intervention_ids: set[str] = set()
    uncertainty_subject = f"gatekeeper-uncertainty/{submission_id}"
    normalized_documents: list[dict[str, Any]] = list(documents)
    for index, document in enumerate(normalized_documents):
        if not isinstance(document, dict):
            continue
        if document.get("type") == INTERVENTION_REQUESTED and document.get("subject") == uncertainty_subject:
            intervention_id = document.get("id")
            if isinstance(intervention_id, str):
                try:
                    intervention_ids.add(normalize_event_id(intervention_id))
                except (ValueError, TypeError, AttributeError):
                    continue
    for index, document in enumerate(normalized_documents):
        if not isinstance(document, dict):
            continue
        if document.get("type") not in expected_types:
            continue
        causation = document.get("causationid")
        if isinstance(causation, str) and same_uuid(causation, submission_id):
            verdict_positions.append((index, document))
    if not verdict_positions:
        return None

    def resolution_position(index: int, document: dict[str, Any]) -> int | None:
        if document.get("type") != INTERVENTION_RESOLVED:
            return None
        causation = document.get("causationid")
        if not isinstance(causation, str):
            return None
        try:
            normalized = normalize_event_id(causation)
        except (ValueError, TypeError, AttributeError):
            return None
        if normalized in intervention_ids:
            return index
        return None

    resolution_positions = [
        position
        for position in (resolution_position(index, document) for index, document in enumerate(normalized_documents) if isinstance(document, dict))
        if position is not None
    ]
    for index, verdict_document in verdict_positions:
        verdict = verdict_document.get("data", {}).get("verdict")
        if verdict == "uncertain" and any(position > index for position in resolution_positions):
            # A human approved re-dispatch after this judgment landed: the
            # verdict is superseded and must not short-circuit re-execution.
            continue
        return verdict_document
    return None


@dataclass(frozen=True)
class DispatcherConfig:
    topic: str = FACTORY_EVENTS_TOPIC
    bootstrap_servers: tuple[str, ...] = ()
    group_id: str = "ai-factory-actor-dispatcher"
    backoff_seconds: tuple[float, float] = (60.0, 300.0)
    poll_seconds: float = 0.2
    start_at_end: bool = False
    state_path: Path = Path(".factory/dispatcher-state/dedup-store.json")
    catalog_path: Path | None = None
    fixture_mode: str = "success"
    job_log_root: Path = Path(".factory/dispatcher-state/job-logs")
    workdir_root: Path = Path(".factory/dispatcher-state/workdirs")
    heartbeat_interval_seconds: float = 30.0
    heartbeat_path: Path = Path(".factory/dispatcher-state/heartbeat.json")


class Dispatcher:
    """Fold matching bus facts into serialized ephemeral actor jobs.

    The dispatcher is deliberately type-only for actor selection. Caused facts
    are completion/intervention consequences rather than independent work
    stimuli, so only root events enter dedup as new triggering work; this avoids
    the fixture completion fact recursively becoming fresh work while keeping
    actor selection itself purely type→actor.
    """

    def __init__(
        self,
        config: DispatcherConfig,
        *,
        catalog: ActorCatalog | None = None,
        store: DispatcherStore | None = None,
        runtime: AcpDockerRuntime | None = None,
        consumer: Any | None = None,
        publisher: Any | None = None,
        replay_scanner: Callable[[], Iterable[Any]] | None = None,
        now: Callable[[], float] = time.time,
        output: Any = None,
    ):
        if config.topic not in ALLOWED_DISPATCH_TOPICS:
            raise DispatcherError(
                f"dispatcher topic {config.topic!r} is not approved; use {sorted(ALLOWED_DISPATCH_TOPICS)}"
            )
        if not config.bootstrap_servers:
            raise DispatcherError("dispatcher requires explicit bootstrap servers")
        if len(config.backoff_seconds) != 2 or any(value <= 0 for value in config.backoff_seconds):
            raise DispatcherError("dispatcher requires exactly two positive retry backoff values")
        self.config = config
        self.contract = Contract.load()
        self.catalog = catalog or load_actor_catalog(config.catalog_path) if config.catalog_path else (catalog or load_actor_catalog())
        self.store = store or DispatcherStore(config.state_path)
        self.runtime = runtime or AcpDockerRuntime(
            job_log_root=config.job_log_root,
            bootstrap_servers=list(config.bootstrap_servers),
            output_topic=config.topic,
            fixture_mode=config.fixture_mode,
        )
        self._consumer = consumer
        self._publisher = publisher
        self._replay_scanner = replay_scanner
        self._now = now
        self._output = output if output is not None else sys.stdout
        self._assigned_at_end = False
        self._closed = False
        self._caused_output_index: dict[str, dict[str, dict[str, Any]]] | None = None
        self._cancellation_index: dict[str, dict[str, Any]] | None = None
        # MP-35: transitive causal truth projection, a rebuildable cache over
        # the same bus snapshot family as the caused-output index. It is
        # invalidated whenever this process observes/publishes a new fact so
        # the transitive cone never goes stale inside one dispatcher run.
        self._causal_truth: CausalTruth | None = None
        # MP-31 liveness heartbeat. The emitter is deliberately passive: the
        # poll loop and the runtime progress callback drive it, so heartbeats
        # continue both in healthy idle periods and while a long job is
        # actively progressing. Emission failures never propagate.
        self.heartbeat = HeartbeatEmitter(
            file_path=config.heartbeat_path,
            interval_seconds=config.heartbeat_interval_seconds,
            publisher=_LazyPublisherProxy(self),
            now=now,
            output=self._output,
        )

    def _heartbeat_progress(self) -> None:
        """Runtime progress callback: heartbeat emission driven by session updates."""
        try:
            self.heartbeat.maybe_emit()
        except Exception:
            pass

    def log(self, event: str, **fields: Any) -> None:
        payload = {"time_unix": self._now(), "component": "actor-dispatcher", "event": event, **fields}
        self._output.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")
        self._output.flush()

    def _create_consumer(self) -> Consumer:
        def on_assign(consumer: Consumer, partitions: list[TopicPartition]) -> None:
            if self.config.start_at_end and not self._assigned_at_end:
                rewritten: list[TopicPartition] = []
                for partition in partitions:
                    try:
                        _low, high = consumer.get_watermark_offsets(partition, timeout=5)
                    except Exception as error:
                        raise DispatcherError(
                            f"cannot initialize dispatcher at current end of {self.config.topic}: {error}"
                        ) from error
                    partition.offset = high
                    rewritten.append(partition)
                consumer.assign(rewritten)
                self._assigned_at_end = True
                self.log("start-at-end-initialized", partitions=[{"partition": p.partition, "offset": p.offset} for p in rewritten])
            else:
                consumer.assign(partitions)

        # Jobs run synchronously inside the poll loop by design (serial
        # posture). The consumer must tolerate the longest possible job:
        # max.poll.interval.ms covers the slowest catalogued actor timeout
        # plus delivery/verification margin, floored at the client default.
        max_timeout = max((actor.runtime.timeout_seconds for actor in self.catalog.actors), default=30.0)
        max_poll_interval_ms = max(300000, int((max_timeout + 600.0) * 1000))
        try:
            return Consumer(
                {
                    "bootstrap.servers": ",".join(self.config.bootstrap_servers),
                    "client.id": "ai-factory-actor-dispatcher",
                    "group.id": self.config.group_id,
                    "enable.auto.commit": False,
                    "enable.auto.offset.store": False,
                    "allow.auto.create.topics": False,
                    "auto.offset.reset": "earliest",
                    "enable.partition.eof": True,
                    "socket.timeout.ms": 5000,
                    "max.poll.interval.ms": max_poll_interval_ms,
                }
            )
        except Exception as error:
            raise DispatcherError(f"cannot create dispatcher Kafka consumer: {type(error).__name__}: {error}") from error

    @property
    def consumer(self) -> Any:
        if self._consumer is None:
            self._consumer = self._create_consumer()
            try:
                self._consumer.subscribe([self.config.topic], on_assign=lambda c, p: self._on_assign(c, p))
            except TypeError:
                # Test doubles often expose subscribe(topics) without callbacks; production uses the callback.
                self._consumer.subscribe([self.config.topic])
            except Exception as error:
                raise DispatcherError(f"cannot subscribe dispatcher consumer: {type(error).__name__}: {error}") from error
        return self._consumer

    def _on_assign(self, consumer: Any, partitions: list[TopicPartition]) -> None:
        if self.config.start_at_end and not self._assigned_at_end:
            rewritten: list[TopicPartition] = []
            for partition in partitions:
                _low, high = consumer.get_watermark_offsets(partition, timeout=5)
                partition.offset = high
                rewritten.append(partition)
            consumer.assign(rewritten)
            self._assigned_at_end = True
            self.log("start-at-end-initialized", partitions=[{"partition": p.partition, "offset": p.offset} for p in rewritten])
        else:
            consumer.assign(partitions)

    @property
    def publisher(self) -> Any:
        if self._publisher is None:
            self._publisher = EventPublisher(topic=self.config.topic)
        return self._publisher

    def _caused_output_fact_types(self) -> set[str]:
        # Catalog entries describe what newly emitted completions use, while
        # the historical v1 facts already on the bus remain terminal proof.
        # Both generations are therefore causal output witnesses.
        return set(CAUSED_OUTPUT_FACT_TYPES)

    def _compatible_completion_types(self, actor: Any) -> set[str]:
        expected = set(actor.expected_completion_fact_types)
        if expected & IMPLEMENTATION_COMPLETED_TYPES:
            expected.update(IMPLEMENTATION_COMPLETED_TYPES)
        if expected & AUDIT_COMPLETED_TYPES:
            expected.update(AUDIT_COMPLETED_TYPES)
        if expected & MERGE_COMPLETED_TYPES:
            expected.update(MERGE_COMPLETED_TYPES)
        if expected & INTAKE_VERDICT_TYPES:
            expected.update(INTAKE_VERDICT_TYPES)
        return expected

    def _truth(self) -> CausalTruth:
        """MP-35 transitive causal truth projection, initialized lazily per process.

        Same rebuildable-cache discipline as the caused-output index: the bus
        replay is the witness, this projection is derived memory. A dispatcher
        restart re-reads the bus and rebuilds it identically. Initialization
        deliberately shares the caused-output index's single bus scan so both
        projections always derive from the same snapshot — never from two
        scans straddling a bus mutation or a scan failure boundary.
        """

        self._caused_outputs()
        assert self._causal_truth is not None
        return self._causal_truth

    def _observe_bus_event(self, event: dict[str, Any]) -> None:
        """Fold one consumed/published caused output into the causal dedup index."""

        if self._causal_truth is not None and isinstance(event, dict):
            self._causal_truth.add(event)
        if self._caused_output_index is None or not isinstance(event, dict):
            return
        if event.get("type") not in self._caused_output_fact_types():
            return
        causation = event.get("causationid")
        event_id = event.get("id")
        if not isinstance(causation, str) or not isinstance(event_id, str):
            return
        try:
            key = normalize_event_id(causation)
        except (ValueError, TypeError, AttributeError):
            return
        self._caused_output_index.setdefault(key, {})[event_id] = event

    def _caused_outputs(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Bus-derived causal output index, initialized once per dispatcher process.

        Restarting with a new consumer group re-reads the bus and rebuilds this
        index, so already-processed historical triggers do not become new work
        merely because Kafka offsets or local retry scheduling state are absent.
        The index is then maintained from facts flowing through this consumer
        and from facts this process publishes itself.
        """

        if self._caused_output_index is None:
            index: dict[str, dict[str, dict[str, Any]]] = {}
            scanned = self._scan_bus_events()
            truth_documents: list[dict[str, Any]] = []
            for item in scanned:
                document = getattr(item, "document", item)
                if not isinstance(document, dict):
                    continue
                truth_documents.append(document)
                if document.get("type") not in self._caused_output_fact_types():
                    continue
                causation = document.get("causationid")
                event_id = document.get("id")
                if not isinstance(causation, str) or not isinstance(event_id, str):
                    continue
                try:
                    key = normalize_event_id(causation)
                except (ValueError, TypeError, AttributeError):
                    continue
                index.setdefault(key, {})[event_id] = document
            self._caused_output_index = index
            # The same single replay pass seeds the cancellation projection:
            # both indexes are bus-derived from one consistent scan, and a
            # scan failure fails closed before either acceptance decision
            # happens — never silently treating work as uncancelled.
            self._cancellation_index = collect_cancellations(scanned)
            if self._causal_truth is None:
                self._causal_truth = CausalTruth(truth_documents)
        return self._caused_output_index

    def _outputs_caused_by_event_id(self, event_id: str) -> list[dict[str, Any]]:
        try:
            key = normalize_event_id(event_id)
        except (ValueError, TypeError, AttributeError):
            return []
        return list(self._caused_outputs().get(key, {}).values())

    def _publish_and_observe(self, event: dict[str, Any]) -> Any:
        metadata = self.publisher.publish(event)
        self._observe_bus_event(event)
        return metadata

    def _observe_cancellation(self, event: dict[str, Any]) -> None:
        """Fold one cancellation fact into the cancellation index."""

        if self._cancellation_index is None or not isinstance(event, dict):
            return
        if event.get("type") != CANCELLATION_REQUESTED_TYPE:
            return
        from ai_factory_events.cancellation import is_operator_cancellation, canonical_uuid

        if not is_operator_cancellation(event):
            return
        work_id = canonical_uuid(event["data"]["work_id"])
        if work_id is not None and work_id not in self._cancellation_index:
            self._cancellation_index[work_id] = event

    def _cancellations(self) -> dict[str, dict[str, Any]]:
        """Bus-derived operator cancellation index, replay-derived like the
        causal output index: initialized once per process from a full scan,
        then maintained from facts flowing through this consumer."""

        if self._cancellation_index is None:
            scanned = self._scan_bus_events()
            self._cancellation_index = collect_cancellations(scanned)
        return self._cancellation_index

    def _refresh_cancellations(self) -> None:
        """Re-scan cancellation truth at a boundary decision point.

        Cancellation checks must not go stale between the consume loop and
        the serialized job boundary: a cancellation published while a job was
        running is bus truth at the chain-progression boundary even when this
        process has not consumed it yet. Facts are immutable and additive, so
        refreshing is a pure union over what is already indexed."""

        scanned = self._scan_bus_events()
        fresh = collect_cancellations(scanned)
        index = self._cancellations()
        for work_id, event in fresh.items():
            index.setdefault(work_id, event)

    def _cancellation_covering(self, event: dict[str, Any]) -> dict[str, Any] | None:
        return cancellation_for_event(event, self._cancellations())

    def _publish_cancellation_applied_once(
        self, cancellation: dict[str, Any], *, boundary: str
    ) -> tuple[dict[str, Any], bool]:
        """Publish the terminal operator-cancelled fact at most once per chain.

        Idempotence is bus-derived: a scan of existing applied facts caused by
        the same cancellation suppresses duplicates across restarts. Returns
        ``(event, created)``.
        """

        scanned = self._scan_bus_events()
        for item in scanned:
            document = getattr(item, "document", item)
            if (
                isinstance(document, dict)
                and document.get("type") in {CANCELLATION_APPLIED_TYPE, CANCELLATION_APPLIED_V2_TYPE}
                and isinstance(document.get("causationid"), str)
                and same_uuid(str(document["causationid"]), str(cancellation["id"]))
            ):
                return document, False
        work_id = str(cancellation["data"]["work_id"])
        # Integration truthfulness: the applied fact records what was done
        # about the cancelled chain's delivery pull request. Chain
        # membership is derived from correlation identity: every fact of one
        # chain carries the chain root as its ``correlationid``, and when
        # the cancelled work id is itself a caused mid-chain event the chain
        # root is that event's own correlationid. Restricting the
        # delivery-PR search to exactly the facts of that one chain makes
        # cross-chain and human-authored pull requests unreachable by
        # construction — the binding no-go.
        truth = self._truth()
        scanned_documents = [
            getattr(item, "document", item)
            for item in scanned
            if isinstance(getattr(item, "document", item), dict)
        ]
        try:
            cancelled_key = normalize_event_id(work_id)
        except (ValueError, TypeError, AttributeError):
            cancelled_key = work_id
        chain_key = cancelled_key
        target_document = truth.by_id.get(work_id)
        if target_document is None:
            for document in scanned_documents:
                try:
                    if normalize_event_id(str(document.get("id") or "")) == cancelled_key:
                        target_document = document
                        break
                except (ValueError, TypeError, AttributeError):
                    continue
        if target_document is not None:
            try:
                chain_key = normalize_event_id(str(target_document.get("correlationid") or cancelled_key))
            except (ValueError, TypeError, AttributeError):
                pass
        chain_documents = []
        seen_ids: set[str] = set()
        for document in list(truth.documents) + scanned_documents:
            document_id = document.get("id")
            if not isinstance(document_id, str) or document_id in seen_ids:
                continue
            member = False
            try:
                if normalize_event_id(str(document.get("correlationid") or "")) == chain_key:
                    member = True
                elif normalize_event_id(document_id) == chain_key:
                    member = True
            except (ValueError, TypeError, AttributeError):
                member = False
            if member:
                seen_ids.add(document_id)
                chain_documents.append(document)
        pr_outcome = cleanup_cancelled_chain_pull_request(cancellation, chain_documents)
        event = construct_event(
            type=CANCELLATION_APPLIED_V2_TYPE,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=cancellation,
            subject=f"work-cancellation/{work_id}",
            data={
                "work_id": work_id,
                "boundary": boundary,
                "pull_request": pr_outcome,
            },
        )
        self._publish_and_observe(event)
        self.log(
            "cancellation-pr-cleanup",
            cancellation_event_id=cancellation["id"],
            work_id=work_id,
            pr_action=pr_outcome.get("action"),
            pr_number=pr_outcome.get("pr_number"),
            boundary=boundary,
        )
        return event, True

    def _apply_cancellation_terminal(
        self, record: dict[str, Any], cancellation: dict[str, Any], *, boundary: str
    ) -> str:
        """Record the operator-cancelled terminal state for one dispatch record."""

        applied, created = self._publish_cancellation_applied_once(cancellation, boundary=boundary)
        self.store.update_record(
            str(record["event_id"]),
            status="cancelled",
            last_failure=None,
            cancellation_event_id=cancellation["id"],
        )
        self.log(
            "job-cancelled-terminal",
            triggering_event_id=record["event_id"],
            cancellation_event_id=cancellation["id"],
            cancellation_applied_event_id=applied["id"],
            cancellation_applied_created=created,
            boundary=boundary,
        )
        return "cancelled"

    def publish_intervention_event_once(self, request: dict[str, Any]) -> tuple[dict[str, Any], Any | None, bool]:
        """Publish an intervention unless one already exists for its causation.

        Exactly-once is causal, not merely in-memory: after a restart or a
        consumer-group change the pre-existing bus fact is visible again and
        suppresses a duplicate publication. Returns ``(event, metadata,
        created)``; metadata is None when publication was idempotently
        suppressed.
        """

        causation = request.get("causationid")
        subject = request.get("subject")
        candidates: list[dict[str, Any]] = []
        if isinstance(causation, str):
            candidates.extend(self._outputs_caused_by_event_id(causation))
        if isinstance(subject, str) and subject:
            # Several chain-level escalation subjects are keyed by the stable
            # implementation id rather than by one possibly-duplicated audit
            # fact. Subject equality therefore supplies the per-chain
            # idempotence that causation equality cannot provide under replay.
            for outputs in self._caused_outputs().values():
                candidates.extend(outputs.values())
        seen: set[str] = set()
        for existing in candidates:
            if existing.get("type") != INTERVENTION_REQUESTED:
                continue
            existing_id = str(existing.get("id"))
            if existing_id in seen:
                continue
            seen.add(existing_id)
            same_causation = isinstance(causation, str) and same_uuid(str(existing.get("causationid", "")), causation)
            same_subject = isinstance(subject, str) and subject and existing.get("subject") == subject
            if same_causation or same_subject:
                # Subject/causation folding is resolution-state-indifferent
                # by design (MP-25): repeat escalation generations of one
                # subject share the single intervention fact, and each
                # human resolution of it is a separate bus fact binding the
                # generation active at its publication time. Exactly-once
                # publication across restarts therefore never depends on
                # local state.
                return existing, None, False
        metadata = self._publish_and_observe(request)
        return request, metadata, True

    def reconcile_interrupted_records(self) -> None:
        """Reconcile records left ``running`` by a dispatcher interruption.

        A bus-visible completion/intervention proves the interrupted job was
        already processed and is folded into terminal state without rerunning.
        Absence of such proof means the work was incomplete, so the persisted
        attempt budget resumes instead of either silently stalling or creating
        an independent duplicate record.
        """

        interrupted = [record for record in self.store.records.values() if record.get("status") == "running"]
        truth = self._truth()
        for record in interrupted:
            event_id = str(record["event_id"])
            outputs = self._outputs_caused_by_event_id(event_id)
            interventions = [event for event in outputs if event.get("type") == INTERVENTION_REQUESTED]
            # MP-35 generation-correct binding: only an UNRESOLVED
            # intervention is the active generation. Resolved historical
            # interventions must never capture the reconciliation of a later
            # interrupted generation — a resolution binds to the generation
            # that was active when it was published, and misbinding it here
            # would either resurrect closed work or strand live work.
            active_interventions = []
            for candidate in interventions:
                candidate_id = candidate.get("id")
                if isinstance(candidate_id, str) and not truth.resolutions_for(candidate_id):
                    active_interventions.append(candidate)
            interventions = active_interventions
            if interventions:
                intervention = interventions[0]
                self.store.update_record(
                    event_id,
                    status="escalated",
                    intervention_request_id=intervention["id"],
                    last_failure=str(record.get("last_failure") or "interrupted job reconciled to existing escalation"),
                )
                self.log(
                    "interrupted-job-reconciled",
                    triggering_event_id=event_id,
                    reconciled_status="escalated",
                    output_event_id=intervention["id"],
                )
                continue
            triggering_event = record.get("triggering_event", {})
            actor = self.catalog.actor_for_type(str(triggering_event.get("type", "")))
            expected = self._compatible_completion_types(actor) if actor is not None else set()
            if actor is not None and actor.gatekeeper is not None:
                # Gatekeeper interruption reconciliation shares the lifecycle's
                # terminality distinction: a superseded uncertain verdict (its
                # intervention already resolved with re-dispatch approval) is
                # not terminal proof. Folding it back into escalation would
                # undo the human's redispatch order exactly when the fresh run
                # was interrupted; absence of an effective verdict correctly
                # resumes the incomplete work instead.
                scanned_documents = [getattr(item, "document", item) for item in self._scan_bus_events()]
                effective = select_effective_gatekeeper_verdict(
                    [document for document in scanned_documents if isinstance(document, dict)],
                    event_id,
                    expected,
                )
                completions = [effective] if effective is not None else []
            else:
                completions = [event for event in outputs if event.get("type") in expected]
            if completions:
                completion = completions[0]
                gatekeeper_outcome: dict[str, Any] | None = None
                if actor is not None and actor.gatekeeper is not None:
                    # The verdict fact is bus reality, but the deterministic
                    # consequence (positive build transposition or uncertainty
                    # escalation) may have been lost in the interruption
                    # window. Re-applying it is idempotent: positive pitch
                    # facts are submission-scoped/causally scanned and
                    # interventions are causally/subject deduplicated.
                    gatekeeper_outcome = self._apply_gatekeeper_outcome(triggering_event, completion, actor)
                if gatekeeper_outcome is not None and gatekeeper_outcome.get("gatekeeper_outcome") == "uncertain":
                    request = gatekeeper_outcome["intervention_request"]
                    self.store.update_record(
                        event_id,
                        status="escalated",
                        completion_event_id=completion["id"],
                        intervention_request_id=request["id"],
                        last_failure="intake gatekeeper returned uncertain; interrupted job reconciled to escalation",
                    )
                    self.log(
                        "interrupted-job-reconciled",
                        triggering_event_id=event_id,
                        reconciled_status="escalated",
                        output_event_id=completion["id"],
                        intervention_request_id=request["id"],
                    )
                    continue
                self.store.update_record(
                    event_id,
                    status="succeeded",
                    completion_event_id=completion["id"],
                    last_failure=None,
                )
                self.log(
                    "interrupted-job-reconciled",
                    triggering_event_id=event_id,
                    reconciled_status="succeeded",
                    output_event_id=completion["id"],
                )
                if actor is not None and actor.audit is not None:
                    # The audit fact is already bus reality; re-running the
                    # auditor would duplicate it, but its deterministic
                    # correction-loop consequence may have been lost in the
                    # interruption window. Re-applying it is idempotent:
                    # correction records key by audit id and interventions are
                    # causally deduplicated.
                    self._apply_audit_outcome(triggering_event, completion, None)
                continue
            self.store.update_record(
                event_id,
                status="scheduled",
                next_attempt_at=self._now(),
                last_failure="dispatcher interrupted while job was running; incomplete work resumed from persisted attempt budget",
            )
            self.log(
                "interrupted-job-resumed",
                triggering_event_id=event_id,
                attempts=int(record.get("attempts", 0)),
            )
        self.reconcile_stalled_escalations()

    def reconcile_stalled_escalations(self) -> None:
        """MP-36: escalated records whose intervention resolution was lost to an interruption.

        ``handle_resolution`` is the only consumer of intervention.resolved facts. If
        the dispatcher dies after a resolution lands on the bus but before it is
        consumed, the escalated record parks forever: the resolution fact is bus
        reality, never redelivered, and nothing re-arms the record. Restart
        reconciliation therefore mechanically classifies every escalated record
        against bus truth:

        - intervention unresolved: legitimately parked before the human, no action;
        - resolution already consumed (the durable ``consumed_resolution_id``
          marker proves the live path applied it): no action — re-applying it
          would undo escalation generations the consumed resolution legitimately
          opened, because escalation subjects are shared across generations;
        - an UNCONSUMED resolution orders abandonment: terminal fold;
        - an UNCONSUMED resolution orders re-dispatch: re-arm through the
          unchanged redispatch path, recording the consumption marker.

        This closes the silent-stall hole correction-cycle records die through,
        but it is chain-shape agnostic: gatekeeper, normal-chain, merger, and
        correction escalations are all covered, because the hole is the lost
        consumption boundary, not the record kind.
        """

        escalated = [record for record in self.store.records.values() if record.get("status") == "escalated"]
        truth = self._truth()
        for record in escalated:
            request_id = record.get("intervention_request_id")
            if not isinstance(request_id, str):
                continue
            resolutions = truth.resolutions_for(request_id)
            if not resolutions:
                continue
            consumed_marker = record.get("consumed_resolution_id")
            unconsumed = [
                (position, candidate)
                for position, candidate in resolutions
                if not (isinstance(consumed_marker, str) and same_uuid(str(candidate.get("id", "")), consumed_marker))
            ]
            if not unconsumed:
                continue
            resolution = unconsumed[-1][1]
            if not self._resolution_requests_redispatch(resolution):
                self.store.update_record(
                    str(record["event_id"]),
                    status="abandoned",
                    intervention_request_id=request_id,
                    consumed_resolution_id=str(resolution.get("id")),
                    last_failure=(
                        "human intervention resolved as abandonment; resolution reconciled after dispatcher interruption: "
                        f"{str(resolution.get('data', {}).get('resolution', ''))[:200]}"
                    ),
                )
                self.log(
                    "stalled-escalation-reconciled-abandoned",
                    triggering_event_id=record["event_id"],
                    intervention_request_id=request_id,
                    resolution_event_id=resolution.get("id"),
                    correction_cycle=(record.get("correction") or {}).get("cycle"),
                )
                continue
            self._arm_operator_guidance(record, resolution)
            self.store.clear_for_redispatch(record, now=self._now(), consumed_resolution_id=str(resolution.get("id")))
            self.log(
                "stalled-escalation-redispatched-after-restart",
                triggering_event_id=record["event_id"],
                intervention_request_id=request_id,
                resolution_event_id=resolution.get("id"),
                correction_cycle=(record.get("correction") or {}).get("cycle"),
                redispatch_count=int(record.get("redispatch_count", 0)),
            )

    def startup_validate(self) -> None:
        # Catalog loading already happened in __init__. Docker is an explicit
        # startup dependency because every actor in this pitch is containerized.
        check_docker_available()
        consumer = self.consumer
        try:
            metadata = consumer.list_topics(topic=self.config.topic, timeout=5)
            topic_metadata = metadata.topics.get(self.config.topic)
        except Exception as error:
            raise DispatcherError(
                f"broker metadata startup check failed closed for {self.config.topic}: {type(error).__name__}: {error}"
            ) from error
        if topic_metadata is None or topic_metadata.error is not None:
            detail = "absent" if topic_metadata is None else str(topic_metadata.error)
            raise DispatcherError(
                f"broker metadata startup check failed closed for {self.config.topic}: {detail}"
            )
        partition_ids = sorted(getattr(topic_metadata, "partitions", {}) or {})
        if partition_ids != [0]:
            # Verdict terminality uses bus order as the causal witness for
            # supersession. Kafka provides that order only inside one
            # partition; a multi-partition topic has no cross-partition total
            # order, so running the intake dispatcher there would silently
            # weaken recovery correctness. Refuse startup rather than
            # improvising an ordering approximation.
            raise DispatcherError(
                f"broker metadata startup check failed closed for {self.config.topic}: "
                f"intake verdict terminality requires exactly one partition [0], found {partition_ids}"
            )
        self.reconcile_interrupted_records()
        self.log(
            "startup-validated",
            topic=self.config.topic,
            group_id=self.config.group_id,
            actors=[actor.catalog_identity for actor in self.catalog.actors],
        )

    def commit_message(self, message: Any) -> None:
        try:
            self.consumer.commit(message=message, asynchronous=False)
        except TypeError:
            # confluent-kafka accepts keyword asynchronous; simple doubles may not.
            self.consumer.commit(message)
        except Exception as error:
            raise DispatcherError(f"cannot commit dispatcher consumer position: {type(error).__name__}: {error}") from error

    def _decode_valid_event(self, message: Any) -> dict[str, Any] | None:
        value = message.value()
        if value is None:
            self.log("message-ignored", reason="missing-value", offset=message.offset())
            return None
        try:
            document = json.loads(value.decode("utf-8"))
        except Exception as error:
            self.log("message-ignored", reason="json-decode-error", error=str(error), offset=message.offset())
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

    @staticmethod
    def _resolution_requests_redispatch(event: dict[str, Any]) -> bool:
        """Whether a human resolution orders the original work re-driven.

        Resolution payloads are human-authored free text plus an optional
        chosen option. The intervention options the factory publishes always
        pair a re-dispatch/re-entry choice with abandonment choices, so the
        truthful discriminator is explicit abandonment language: a resolution
        that does not mention abandonment in either field is an order to
        re-drive the original work. An ABANDONED intervention is terminal —
        its chain never redispatches regardless of what local records say.
        """

        data = event.get("data", {}) if isinstance(event.get("data"), dict) else {}
        text = f"{data.get('chosen_option', '')} {data.get('resolution', '')}".lower()
        return "abandon" not in text

    def _arm_operator_guidance(self, record: dict[str, Any], resolution: dict[str, Any]) -> None:
        """Carry the human resolution's guidance text into the re-armed dispatch.

        The resolution is the only channel through which an operator can
        instruct the correction/redispatch builder. The binary redispatch
        classification consumes the fact as a yes/no signal; without this
        wiring the guidance text evaporated and correction builders re-spun
        the same findings. The guidance is additive context: it never alters
        the redispatch classification, the escalation contracts, or the audit
        findings — it only enriches the correction record (or plain retry
        record) so the rendered builder prompt carries it.
        """

        data = resolution.get("data", {}) if isinstance(resolution.get("data"), dict) else {}
        guidance = str(data.get("resolution", "") or "").strip()
        if not guidance:
            return
        correction = record.get("correction")
        if isinstance(correction, dict) and str(correction.get("operator_guidance") or "") != guidance:
            correction["operator_guidance"] = guidance
            self.store.update_record(str(record["event_id"]), correction=correction)
        elif correction is None and str(record.get("operator_guidance") or "") != guidance:
            # Plain retry-exhaustion redispatch: no correction context exists,
            # so the guidance travels on the record itself and is injected
            # into the dispatch preparation below.
            self.store.update_record(str(record["event_id"]), operator_guidance=guidance)

    def _intervention_terminal_resolution(self, intervention_id: str) -> dict[str, Any] | None:
        """Latest resolution fact for one intervention request, from bus truth."""

        truth = self._truth()
        resolutions = truth.resolutions_for(intervention_id)
        if not resolutions:
            return None
        return resolutions[-1][1]

    def handle_resolution(self, event: dict[str, Any]) -> bool:
        record = self.store.find_escalation_for_resolution(event)
        if record is None:
            return False
        redispatch_count = int(record.get("redispatch_count", 0)) + 1
        if not self._resolution_requests_redispatch(event):
            # Terminal abandonment: the chain closes, loudly, in place. No
            # redispatch record is armed; reconciliation treats the resolved
            # intervention as final truth for the chain. The consumed marker is
            # still recorded: restart reconciliation must never re-apply a
            # resolution the live processing path already folded.
            self.store.update_record(
                str(record["event_id"]),
                status="abandoned",
                intervention_request_id=record.get("intervention_request_id"),
                consumed_resolution_id=str(event["id"]),
                last_failure=f"human intervention resolved as abandonment: {event.get('data', {}).get('resolution', '')[:200]}",
            )
            self.log(
                "intervention-resolution-abandoned",
                resolution_event_id=event["id"],
                triggering_event_id=record["event_id"],
                redispatch_count=redispatch_count,
            )
            return True
        self._arm_operator_guidance(record, event)
        self.store.clear_for_redispatch(record, now=self._now(), consumed_resolution_id=str(event["id"]))
        self.log(
            "intervention-resolution-applied",
            resolution_event_id=event["id"],
            triggering_event_id=record["event_id"],
            redispatch_count=redispatch_count,
        )
        return True

    def _terminal_chain_truth(self, triggering_event: dict[str, Any]) -> dict[str, Any] | None:
        """MP-35 root-cause terminality witness for one triggering event.

        Answers, purely from bus truth: is acting on this trigger already
        decided history? Returns a terminal fact document plus a reason, or
        None when the work legitimately remains incomplete. Covers the three
        terminal families:

        - merge completion anywhere in the transitive causal cone of the
          trigger or its chain ancestors (zombie chain resurrection guard);
        - an intervention escalation in the cone that is UNRESOLVED (the work
          is already parked in front of a human; re-executing or re-escalating
          duplicates it);
        - an intervention escalation in the cone resolved as ABANDONMENT
          (terminal closure; never redispatched by anyone).

        A resolution that ordered re-dispatch is NOT terminal: the redispatch
        path owns the fresh generation, and direct-causation dedup plus
        per-generation verdict terminality govern it as before.
        """

        truth = self._truth()
        event_id = str(triggering_event.get("id", ""))
        if not event_id:
            return None
        cone_ids: set[str] = truth.transitive_descendants(event_id)
        cone_ids.add(event_id)
        for ancestor in truth.ancestors(event_id):
            cone_ids.add(ancestor)
            cone_ids.update(truth.transitive_descendants(ancestor))

        # Merge terminality inside the full chain cone.
        for document in truth.documents:
            document_id = document.get("id")
            if isinstance(document_id, str) and document_id in cone_ids and document.get("type") in MERGE_COMPLETED_TYPES:
                return {"terminal_fact": document, "terminal_reason": "chain-already-merged"}

        # Escalation truth inside the chain cone, in bus order.
        interventions: list[dict[str, Any]] = []
        for document in truth.documents:
            document_id = document.get("id")
            if (
                isinstance(document_id, str)
                and document_id in cone_ids
                and document.get("type") == INTERVENTION_REQUESTED
            ):
                interventions.append(document)
        # The newest escalation in the cone is the live state of the chain.
        for intervention in reversed(interventions):
            intervention_id = intervention.get("id")
            if not isinstance(intervention_id, str):
                continue
            resolution = self._intervention_terminal_resolution(intervention_id)
            if resolution is None:
                return {"terminal_fact": intervention, "terminal_reason": "chain-escalation-unresolved"}
            if not self._resolution_requests_redispatch(resolution):
                return {"terminal_fact": resolution, "terminal_reason": "chain-escalation-abandoned"}
            # Redispatch-approved resolutions open a fresh generation; keep
            # scanning older interventions only for terminal evidence, then
            # fall through to legitimate re-execution.
        return None

    def handle_event(self, event: dict[str, Any]) -> str:
        # Initialize/observe the bus-derived causal output index before making
        # any acceptance decision. If the bus cannot be replayed, acceptance
        # fails closed rather than risking replay duplication.
        self._caused_outputs()
        self._observe_bus_event(event)
        self._observe_cancellation(event)
        if event["type"] == CANCELLATION_REQUESTED_TYPE:
            return "cancellation-observed"
        if event["type"] == INTERVENTION_RESOLVED:
            return "resolution-applied" if self.handle_resolution(event) else "resolution-unmatched"

        actor = self.catalog.actor_for_type(event["type"])
        if "causationid" in event:
            # Completion facts are usually caused consequences, not new
            # stimuli. MP-15 exception: a caused fact whose type is a
            # catalogued trigger of a DIFFERENT lifecycle stage (the auditor
            # reacts to implementation.completed) is legitimate new work. An
            # actor's own completion fact type never re-triggers that actor —
            # this keeps fixture-style type loops impossible.
            if actor is None or event["type"] in actor.expected_completion_fact_types:
                return "caused-fact-ignored"
        if actor is None:
            return "type-unmatched"
        existing_outputs = self._outputs_caused_by_event_id(str(event["id"]))
        if existing_outputs:
            self.log(
                "trigger-output-deduplicated",
                event_id=event["id"],
                event_type=event["type"],
                actor=actor.catalog_identity,
                output_event_ids=[str(output.get("id")) for output in existing_outputs],
                output_types=[str(output.get("type")) for output in existing_outputs],
            )
            return "deduplicated"
        # MP-35 terminal chain truth: a trigger whose chain consequences are
        # already bus reality (merged delivery, unresolved escalation, or
        # abandoned resolution anywhere in the transitive causal cone) is
        # folded, never re-executed — regardless of which intermediate fact
        # causally carries the terminal proof.
        terminal = self._terminal_chain_truth(event)
        if terminal is not None:
            terminal_fact = terminal["terminal_fact"]
            self.log(
                "trigger-folded-terminal-chain-truth",
                event_id=event["id"],
                event_type=event["type"],
                actor=actor.catalog_identity,
                terminal_reason=terminal["terminal_reason"],
                terminal_fact_id=terminal_fact.get("id"),
                terminal_fact_type=terminal_fact.get("type"),
            )
            # A merged chain is terminal regardless of the record's prior
            # state: folding the record to succeeded is exactly what the
            # execution-time merger already-merged path would conclude, so
            # acceptance-time folding converges to the same terminal record
            # instead of keeping dead scheduling state alive.
            if str(terminal["terminal_reason"]) == "chain-already-merged":
                existing_record = self.store.records.get(self.store.key_for_event(event))
                if existing_record is not None and existing_record.get("status") not in {"succeeded", "escalated", "abandoned"}:
                    self.store.update_record(
                        str(existing_record["event_id"]),
                        status="succeeded",
                        completion_event_id=terminal_fact.get("id"),
                        last_failure=None,
                        already_integrated=True,
                    )
            return "deduplicated-terminal-chain"
        record, created = self.store.add_trigger(event, now=self._now())
        cancellation = self._cancellation_covering(event)
        if cancellation is not None and created:
            # Operator cancellation predates dispatch of this trigger: the
            # work never launches. The terminal cancelled state is recorded
            # through the machinery-applied fact at the pre-launch boundary.
            self._apply_cancellation_terminal(record, cancellation, boundary="pre-launch")
            return "cancelled"
        self.log(
            "trigger-accepted" if created else "trigger-deduplicated",
            event_id=event["id"],
            event_type=event["type"],
            actor=actor.catalog_identity,
            status=record.get("status"),
        )
        return "accepted" if created else "deduplicated"

    def handle_kafka_message(self, message: Any) -> str:
        event = self._decode_valid_event(message)
        if event is None:
            self.commit_message(message)
            return "invalid-ignored"
        outcome = self.handle_event(event)
        # The durable dedup record is written before dispatch, so consumed input
        # can be committed immediately. If a crash lands in the narrow
        # store-written/commit-missing window, redelivery is folded into the
        # same dedup record rather than becoming independent duplicate work.
        # "deduplicated-terminal-chain" is terminal-safe to commit: the fold is
        # derived entirely from bus history already durably published (the
        # terminal fact and its causal cone are bus reality before the event
        # is consumed). Replaying the folded event after a restart would only
        # re-derive the same fold, so committing the offset loses nothing and
        # avoids re-scanning the duplicate on every boot.
        if outcome in {"accepted", "deduplicated", "deduplicated-terminal-chain", "type-unmatched", "caused-fact-ignored", "resolution-applied", "resolution-unmatched", "cancellation-observed", "cancelled"}:
            self.commit_message(message)
        return outcome

    def _scan_bus_events(self) -> list[Any]:
        if self._replay_scanner is not None:
            return list(self._replay_scanner())
        return list(
            replay_events(
                self.config.topic,
                bootstrap_servers=self.config.bootstrap_servers,
                timeout_seconds=10,
                contract=self.contract,
            )
        )

    def scan_completion(
        self,
        triggering_event: dict[str, Any],
        actor: ActorEntry,
        *,
        causation_id: str | None = None,
    ) -> dict[str, Any] | None:
        scanned = self._scan_bus_events()
        trigger_id = str(causation_id or triggering_event["id"])
        expected = self._compatible_completion_types(actor)
        for item in scanned:
            document = getattr(item, "document", item)
            if not isinstance(document, dict):
                continue
            if document.get("type") not in expected:
                continue
            causation = document.get("causationid")
            if isinstance(causation, str) and same_uuid(causation, trigger_id):
                return document
        return None

    def scan_gatekeeper_terminality(self, actor: ActorEntry, *, causation_id: str) -> tuple[dict[str, Any] | None, str | None]:
        """Scan bus order once and return ``(effective verdict, generation boundary)``.

        The two projections must come from the same ordered bus snapshot:
        reconciliation chooses the effective terminal verdict, while recovery
        keys checkpoint reuse to the resolution generation that verdict
        terminality implies. Reading them independently could mix causal
        generations across a scan boundary.
        """

        scanned = self._scan_bus_events()
        documents = [getattr(item, "document", item) for item in scanned]
        documents = [document for document in documents if isinstance(document, dict)]
        expected = self._compatible_completion_types(actor)
        return (
            select_effective_gatekeeper_verdict(documents, str(causation_id), expected),
            select_gatekeeper_redispatch_boundary(documents, str(causation_id), expected),
        )

    def scan_effective_gatekeeper_verdict(self, actor: ActorEntry, *, causation_id: str) -> dict[str, Any] | None:
        """Bus scan that selects the effective terminal verdict for one intake submission.

        Unlike plain first-match completion scanning, this distinguishes
        verdict terminality: a prior ``uncertain`` verdict whose uncertainty
        intervention was subsequently resolved (human-approved re-dispatch) is
        superseded and must not short-circuit the fresh execution the human
        ordered, while positive/negative verdicts and unresolved uncertain
        verdicts remain effective reconciliation targets.
        """

        effective, _boundary = self.scan_gatekeeper_terminality(actor, causation_id=causation_id)
        return effective

    def _failure_outcome(self, result: JobResult) -> str:
        if job_execution_succeeded(result):
            return "missing-expected-fact"
        return result.outcome

    def publish_escalation(
        self,
        triggering_event: dict[str, Any],
        failure: str,
        log_paths: list[str],
        *,
        record: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Correction-cycle records are keyed by the audit/merger fact whose id
        # is the completion-scan causation, not by the pitch they re-drive.
        # Keying the exhaustion escalation causation/subject by the retained
        # pitch event would mismatch the record key in both directions: the
        # record's intervention pointer could never resolve-match the request
        # the dispatcher itself just published, and cross-cycle correction
        # records reusing one pitch subject could share a single escalation
        # fact across cycles. The record key is the correction-cycle
        # identity; the correction context travels in the payload so the
        # human sees branch, cycle, and audit causation.
        correction = (record or {}).get("correction")
        if correction is not None and record is not None:
            causation_event = correction.get("causation_event") if isinstance(correction.get("causation_event"), dict) else None
            escalation_cause = causation_event if causation_event is not None else triggering_event
            escalation_key = str(record["event_id"])
        else:
            escalation_cause = triggering_event
            escalation_key = str(triggering_event["id"])
        context_lines = (
            f"Dispatch record {escalation_key} driven by triggering event {triggering_event['id']} "
            f"of type {triggering_event['type']} failed after three attempts. Final failure class: {failure}. "
            f"Retained job logs: {', '.join(log_paths)}."
        )
        if correction is not None:
            context_lines += (
                f" This is a correction-cycle dispatch (cycle {correction.get('cycle')}, feedback kind "
                f"{correction.get('feedback_kind', 'audit-reject')}) continuing branch {correction.get('branch')} "
                f"from audit causation {correction.get('audit_event_id')}; the correction investment "
                "is stranded until a human resolves this escalation."
            )
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=escalation_cause,
            subject=f"dispatcher-retry-exhaustion/{escalation_key}",
            data={
                "summary": "Automated actor retries exhausted",
                "context": context_lines,
                "options": [
                    "approve re-dispatch of the original triggering event",
                    "abandon this work item",
                ],
            },
        )
        request, metadata, created = self.publish_intervention_event_once(request)
        if created:
            self.log(
                "intervention-request-published",
                intervention_request_id=request["id"],
                triggering_event_id=triggering_event["id"],
                topic=metadata.topic,
                partition=metadata.partition,
                offset=metadata.offset,
            )
        else:
            self.log(
                "intervention-request-publication-deduplicated",
                intervention_request_id=request["id"],
                triggering_event_id=triggering_event["id"],
            )
        return request

    def _write_lifecycle_failure_log(self, job_id: str, actor: ActorEntry, triggering_event: dict[str, Any], attempt: int, outcome: str, error: str) -> Path:
        self.config.job_log_root.mkdir(parents=True, exist_ok=True)
        log_path = self.config.job_log_root / f"{job_id}.json"
        details = {
            "schema_version": 1,
            "job_id": job_id,
            "outcome": outcome,
            "exit_code": None,
            "error": error,
            "actor_catalog_identity": actor.catalog_identity,
            "actor_identity": actor.actor_urn,
            "triggering_event_id": str(triggering_event["id"]),
            "attempt": attempt,
            "lifecycle_stage": "pre-container",
        }
        temporary = log_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(details, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, log_path)
        return log_path

    def _lifecycle_checkpoint_path(self, job_id: str) -> Path:
        return self.config.job_log_root / f"{job_id}.lifecycle.json"

    @staticmethod
    def _read_json_file(path: Path) -> dict[str, Any] | None:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        return document if isinstance(document, dict) else None

    def _find_recoverable_git_execution(
        self,
        *,
        event_key: str,
        correction: dict[str, Any] | None,
    ) -> tuple[DeliveryContext, JobResult, dict[str, Any], Path] | None:
        """Find durable post-session work for an interrupted git-delivery job.

        Recovery uses only portable evidence: the persisted lifecycle checkpoint,
        the retained workdir, and the runtime checkpoint written before ACP
        teardown. No process identity, host identity, systemd state, or lock is
        consulted. Only a captured ACP stop_reason authorizes skipping a fresh
        agent execution; absent or incomplete sessions are retried normally.
        """

        expected_cycle = int((correction or {}).get("cycle", 0))
        candidates: list[tuple[float, dict[str, Any], dict[str, Any], Path]] = []
        for lifecycle_path in sorted(self.config.job_log_root.glob(f"{event_key}-attempt-*.lifecycle.json")):
            lifecycle = self._read_json_file(lifecycle_path)
            if not lifecycle:
                continue
            context_doc = lifecycle.get("delivery_context")
            if not isinstance(context_doc, dict):
                continue
            if int(context_doc.get("correction_cycle", 0)) != expected_cycle:
                continue
            recovered_job_id = str(lifecycle.get("job_id", ""))
            if not recovered_job_id:
                continue
            runtime_checkpoint_path = self.config.job_log_root / f"{recovered_job_id}.checkpoint.json"
            runtime_checkpoint = self._read_json_file(runtime_checkpoint_path)
            if not runtime_checkpoint:
                continue
            protocol_result = runtime_checkpoint.get("protocol_result")
            if not isinstance(protocol_result, dict) or not protocol_result.get("stop_reason"):
                continue
            try:
                context = delivery_context_from_checkpoint(context_doc)
            except (DeliveryError, KeyError, TypeError, ValueError):
                continue
            if not context.workdir.is_dir():
                continue
            moment = float(runtime_checkpoint.get("checkpoint_updated_at_unix") or 0)
            candidates.append((moment, lifecycle, runtime_checkpoint, lifecycle_path))
        if not candidates:
            return None
        _moment, lifecycle, runtime_checkpoint, lifecycle_path = max(candidates, key=lambda item: item[0])
        context = delivery_context_from_checkpoint(lifecycle["delivery_context"])
        recovered_job_id = str(lifecycle["job_id"])
        final_log_path = self.config.job_log_root / f"{recovered_job_id}.json"
        if not final_log_path.exists():
            # The dispatcher died after the ACP result existed but before the
            # runtime returned/registered it. Promote the last durable
            # checkpoint to the standard job-log shape without inventing
            # fields: missing runtime-only fields remain missing.
            write_json_atomic(final_log_path, dict(runtime_checkpoint))
        result = JobResult(
            job_id=recovered_job_id,
            outcome="exited",
            exit_code=runtime_checkpoint.get("exit_code"),
            error=None,
            log_path=final_log_path,
            started_at=float(runtime_checkpoint.get("started_at_unix") or runtime_checkpoint.get("checkpoint_updated_at_unix") or self._now()),
            finished_at=float(runtime_checkpoint.get("checkpoint_updated_at_unix") or self._now()),
            session_completed=True,
            acp_session_metadata=runtime_checkpoint.get("acp_session_metadata") if isinstance(runtime_checkpoint.get("acp_session_metadata"), dict) else None,
        )
        return context, result, lifecycle, lifecycle_path

    def _find_recoverable_session_execution(
        self,
        *,
        event_key: str,
        lifecycle_kind: str,
        context_loader: Callable[[dict[str, Any]], Any],
        verdict_filename: str,
        required_generation_boundary: str | None | object = GENERATION_BOUNDARY_UNSET,
    ) -> tuple[Any, JobResult, dict[str, Any], Path] | None:
        """Find durable post-session work for an interrupted verdict-artifact job.

        MP-21 audit correction: the same checkpoint-first recovery discipline
        as the builder git-delivery path, generalized to the verdict-artifact
        actor lifecycles. Recovery is authorized only when portable evidence
        proves the session result was captured AND the agent's output artifact
        survived with it:

        - the lifecycle checkpoint written before the container run, carrying
          the serialized credential-free context;
        - the runtime checkpoint with a captured ACP ``stop_reason``;
        - the retained workdir still holding the verdict artifact.

        Absent or incomplete sessions, missing verdict artifacts, and destroyed
        workdirs are not recovered — they are retried normally, because no
        completed reusable work exists. Only the mechanical registration/
        publication steps resume; the stochastic agent is never re-executed
        for work whose verdict was already captured.

        Gatekeeper callers additionally pass the bus-derived redispatch
        generation boundary. A checkpoint whose recorded boundary differs is
        inert even when every MP-21 artifact survives: it belongs to a verdict
        generation superseded by human resolution, and reusing it would
        resurrect a judgment the human explicitly ordered beyond. Legacy
        generation-zero checkpoints have no boundary field and therefore match
        only the unresolved initial generation (``None``), never a
        post-resolution generation.
        """

        candidates: list[tuple[float, dict[str, Any], dict[str, Any], Path]] = []
        for lifecycle_path in sorted(self.config.job_log_root.glob(f"{event_key}-attempt-*.lifecycle.json")):
            lifecycle = self._read_json_file(lifecycle_path)
            if not lifecycle:
                continue
            if lifecycle.get("lifecycle_kind") != lifecycle_kind:
                continue
            if required_generation_boundary is not GENERATION_BOUNDARY_UNSET and not same_optional_event_id(
                lifecycle.get("generation_boundary_event_id"), required_generation_boundary
            ):
                # The artifact may be perfectly durable and still be causally
                # inert: durability evidence proves work completed, but only
                # terminality/generation identity proves that reusing it is
                # still the effective judgment rather than resurrection of a
                # superseded one.
                continue
            context_doc = lifecycle.get("session_context")
            if not isinstance(context_doc, dict):
                continue
            recovered_job_id = str(lifecycle.get("job_id", ""))
            if not recovered_job_id:
                continue
            runtime_checkpoint = self._read_json_file(
                self.config.job_log_root / f"{recovered_job_id}.checkpoint.json"
            )
            if not runtime_checkpoint:
                continue
            protocol_result = runtime_checkpoint.get("protocol_result")
            if not isinstance(protocol_result, dict) or not protocol_result.get("stop_reason"):
                continue
            try:
                context = context_loader(context_doc)
            except Exception:
                continue
            if not context.workdir.is_dir():
                continue
            if not (context.workdir / verdict_filename).is_file():
                continue
            moment = float(runtime_checkpoint.get("checkpoint_updated_at_unix") or 0)
            candidates.append((moment, lifecycle, runtime_checkpoint, lifecycle_path))
        if not candidates:
            return None
        _moment, lifecycle, runtime_checkpoint, lifecycle_path = max(candidates, key=lambda item: item[0])
        context = context_loader(lifecycle["session_context"])
        recovered_job_id = str(lifecycle["job_id"])
        final_log_path = self.config.job_log_root / f"{recovered_job_id}.json"
        if not final_log_path.exists():
            # Same promotion discipline as the builder path: the dispatcher
            # died after capture but before the runtime returned/registered.
            write_json_atomic(final_log_path, dict(runtime_checkpoint))
        result = JobResult(
            job_id=recovered_job_id,
            outcome="exited",
            exit_code=runtime_checkpoint.get("exit_code"),
            error=None,
            log_path=final_log_path,
            started_at=float(runtime_checkpoint.get("started_at_unix") or runtime_checkpoint.get("checkpoint_updated_at_unix") or self._now()),
            finished_at=float(runtime_checkpoint.get("checkpoint_updated_at_unix") or self._now()),
            session_completed=True,
            acp_session_metadata=runtime_checkpoint.get("acp_session_metadata") if isinstance(runtime_checkpoint.get("acp_session_metadata"), dict) else None,
        )
        return context, result, lifecycle, lifecycle_path

    def _run_job_lifecycle(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
        record: dict[str, Any] | None = None,
    ) -> tuple[JobResult, dict[str, Any] | None]:
        """Run one job, wrapping actors in their lifecycle.

        Git-enabled actors: routing block parse (fail closed, never guesses)
        -> prepare_workdir through the MP-11 adapter -> mount and run the
        containerized agent -> credential re-scan -> inspect_diff ->
        push_branch -> open_pr -> mechanical completion emission. Auditor
        actors (MP-15): causal pitch lookup -> audit input acquisition ->
        containerized semantic judgment -> mechanical verdict validation ->
        audit.completed emission. Every failure becomes a job failure outcome
        flowing into the unchanged retry/escalation machinery.

        Resolution is registry-first: actors carrying the additive optional
        ``lifecycle`` catalog field resolve through the declarative
        LIFECYCLE_HANDLERS registry. Entries without it fall back to the
        legacy boolean markers with unchanged semantics. An unknown registry
        name is corrupt declarative data and fails closed before any
        container runs.
        """

        resolved_lifecycle = lifecycle_name_for(actor)
        if resolved_lifecycle is None:
            # Plain actors without any lifecycle wrapper run bare through the
            # runtime, exactly as before the registry existed.
            return self.runtime.run_job(actor, triggering_event, attempt=attempt, progress_callback=self._heartbeat_progress), None
        handler = LIFECYCLE_HANDLERS.get(resolved_lifecycle)
        if handler is None:
            # An explicit lifecycle name absent from the registry is corrupt
            # declarative data and must fail closed before any container runs
            # — never silently degrade into a plain runtime run.
            job_id = f"{triggering_event['id']}-attempt-{attempt}-{uuid.uuid4().hex[:8]}"
            started = self._now()
            error = f"unknown lifecycle {actor.lifecycle!r}: not present in the lifecycle registry"
            log_path = self._write_lifecycle_failure_log(job_id, actor, triggering_event, attempt, "lifecycle-unknown", error)
            return JobResult(
                job_id=job_id,
                outcome="lifecycle-unknown",
                exit_code=None,
                error=error,
                log_path=log_path,
                started_at=started,
                finished_at=self._now(),
            ), None
        return handler(self, actor, triggering_event, attempt=attempt, record=record)

    def _run_builder_lifecycle(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
        record: dict[str, Any] | None = None,
    ) -> tuple[JobResult, dict[str, Any] | None]:
        """Compatibility shim: the implementation moved verbatim into
        ``ai_factory_runtime.lifecycle_builder.run_builder_lifecycle``; this
        method only binds self so existing call sites and test seams keep
        resolving unchanged."""
        return run_builder_lifecycle(self, actor, triggering_event, attempt=attempt, record=record)

    def _run_merger_lifecycle(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
        record: dict[str, Any] | None = None,
    ) -> tuple[JobResult, dict[str, Any] | None]:
        """Compatibility shim: the implementation moved verbatim into
        ``ai_factory_runtime.lifecycle_merger.run_merger_lifecycle``; this
        method only binds self so existing call sites and test seams keep
        resolving unchanged."""
        return run_merger_lifecycle(self, actor, triggering_event, attempt=attempt, record=record)

    def _finalize_merger_record(
        self,
        record: dict[str, Any],
        receipt: dict[str, Any],
        attempt: int,
    ) -> str:
        """Compatibility shim: see ``lifecycle_merger.finalize_merger_record``."""
        return finalize_merger_record(self, record, receipt, attempt)

    def _run_audit_lifecycle(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
    ) -> tuple[JobResult, dict[str, Any] | None]:
        """Compatibility shim: the implementation moved verbatim into
        ``ai_factory_runtime.lifecycle_audit.run_audit_lifecycle``; this
        method only binds self so existing call sites and test seams keep
        resolving unchanged."""
        return run_audit_lifecycle(self, actor, triggering_event, attempt=attempt)

    def _run_gatekeeper_lifecycle(
        self,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
    ) -> tuple[JobResult, dict[str, Any] | None]:
        """Compatibility shim: the implementation moved verbatim into
        ``ai_factory_runtime.lifecycle_gatekeeper.run_gatekeeper_lifecycle``;
        this method only binds self so existing call sites and test seams
        keep resolving unchanged."""
        return run_gatekeeper_lifecycle(self, actor, triggering_event, attempt=attempt)

    def _write_gatekeeper_success_result(
        self,
        *,
        job_id: str,
        actor: ActorEntry,
        event_key: str,
        attempt: int,
        started: float,
        lifecycle_stage: str,
    ) -> JobResult:
        """Compatibility shim: see ``lifecycle_gatekeeper.write_gatekeeper_success_result``."""
        return write_gatekeeper_success_result(
            self, job_id=job_id, actor=actor, event_key=event_key, attempt=attempt,
            started=started, lifecycle_stage=lifecycle_stage,
        )

    def _publish_gatekeeper_completion(
        self,
        *,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        verdict_document: dict[str, Any],
        context: Any,
        result: JobResult,
        mark_lifecycle: Callable[..., None],
    ) -> dict[str, Any]:
        """Compatibility shim: see ``lifecycle_gatekeeper.publish_gatekeeper_completion``."""
        return publish_gatekeeper_completion(
            self, actor=actor, triggering_event=triggering_event, verdict_document=verdict_document,
            context=context, result=result, mark_lifecycle=mark_lifecycle,
        )

    def _apply_gatekeeper_outcome(
        self,
        submission_event: dict[str, Any],
        verdict_event: dict[str, Any],
        actor: ActorEntry,
    ) -> dict[str, Any]:
        """Deterministic post-verdict choreography for MP-25.

        The first buildable outcome applied for a submission is mechanically
        transposed into one ``pitch.approved`` fact caused by that verdict;
        later positive verdicts for the same stable submission subject reuse
        the existing bus fact instead of creating another trigger. The
        pre-existing builder remains the sole reactor to that type. Negative
        verdicts are terminal feedback facts. Uncertain verdicts escalate through the same
        human-intervention machinery as the rest of the factory — they are
        never converted into buildable/not-buildable by a coin flip.
        """

        data = verdict_event.get("data", {})
        verdict = data.get("verdict")
        if verdict == "buildable":
            # Positive triggering is submission-scoped, not verdict-scoped.
            # Ack-timeout ambiguity or a retried semantic judgment can produce
            # two distinct verdict facts for the same submission. Each verdict
            # has a different id, so causation-only dedupe is insufficient.
            # The stable bus subject ``intake-build/<submission-id>`` is the
            # idempotence key: at most one positive-trigger pitch may exist for
            # one submission, regardless of which positive verdict caused it.
            positive_subject = f"intake-build/{submission_event['id']}"
            scanned = self._scan_bus_events()
            existing: list[dict[str, Any]] = []
            for item in scanned:
                document = getattr(item, "document", item)
                if not isinstance(document, dict):
                    continue
                if document.get("type") != PITCH_APPROVED:
                    continue
                same_subject = document.get("subject") == positive_subject
                same_verdict_causation = isinstance(document.get("causationid"), str) and same_uuid(
                    str(document.get("causationid")), str(verdict_event["id"])
                )
                if same_subject or same_verdict_causation:
                    existing.append(document)
            if existing:
                pitch_event = existing[0]
                created = False
            else:
                submission_data = submission_event.get("data", {})
                pitch_event = construct_event(
                    type=PITCH_APPROVED,
                    source=RUNTIME_SOURCE,
                    actor=actor.actor_urn,
                    caused_by=verdict_event,
                    subject=positive_subject,
                    data={
                        "title": str(submission_data.get("title", "intake work submission")),
                        "pitch_text": build_pitch_text_from_submission(submission_data),
                    },
                )
                metadata = self._publish_and_observe(pitch_event)
                created = True
                self.log(
                    "gatekeeper-positive-build-trigger-published",
                    submission_event_id=submission_event["id"],
                    verdict_event_id=verdict_event["id"],
                    pitch_event_id=pitch_event["id"],
                    topic=metadata.topic,
                    partition=metadata.partition,
                    offset=metadata.offset,
                )
            return {
                "gatekeeper_outcome": "positive",
                "pitch_event": pitch_event,
                "pitch_created": created,
            }
        if verdict == "uncertain":
            feedback = data.get("feedback", [])
            feedback_text = json.dumps(feedback, ensure_ascii=True, indent=2, sort_keys=True)
            request = construct_event(
                type=INTERVENTION_REQUESTED,
                source=DISPATCHER_SOURCE,
                actor=DISPATCHER_ACTOR,
                caused_by=verdict_event,
                subject=f"gatekeeper-uncertainty/{submission_event['id']}",
                data={
                    "summary": "Intake gatekeeper verdict is uncertain; human judgment required",
                    "context": (
                        f"Submission {submission_event['id']} ({submission_event.get('data', {}).get('title', 'untitled')}) "
                        f"received an uncertain buildability verdict. Gatekeeper summary: {data.get('summary', '')}. "
                        f"Structured uncertainty feedback: {feedback_text}. "
                        "The factory did not auto-decide this judgment call. Resolve with human guidance, or abandon and resubmit sharper work as a new causally linked intake submission."
                    ),
                    "options": [
                        "provide guidance and approve re-dispatch of the original submission",
                        "abandon this submission and resubmit a sharpened causally linked intake submission",
                    ],
                },
            )
            request, _metadata, created = self.publish_intervention_event_once(request)
            self.log(
                "gatekeeper-uncertainty-escalated" if created else "gatekeeper-uncertainty-escalation-deduplicated",
                submission_event_id=submission_event["id"],
                verdict_event_id=verdict_event["id"],
                intervention_request_id=request["id"],
            )
            return {
                "gatekeeper_outcome": "uncertain",
                "intervention_request": request,
                "intervention_created": created,
            }
        if verdict == "not-buildable":
            self.log(
                "gatekeeper-negative-terminal",
                submission_event_id=submission_event["id"],
                verdict_event_id=verdict_event["id"],
                feedback_count=len(data.get("feedback", [])),
            )
            return {"gatekeeper_outcome": "negative"}
        self.log(
            "gatekeeper-outcome-unexpected",
            submission_event_id=submission_event["id"],
            verdict_event_id=verdict_event["id"],
            verdict=verdict,
        )
        return {"gatekeeper_outcome": "unexpected", "verdict": verdict}

    def _apply_audit_outcome(
        self,
        implementation_event: dict[str, Any],
        audit_event: dict[str, Any],
        receipt: dict[str, Any] | None,
    ) -> None:
        """MP-15 correction-loop choreography after a verified audit fact.

        Pass requires no further action in v1. A reject re-dispatches the
        builder with the findings as correction context on the SAME
        branch/PR, bounded to MAX_IMPLEMENTATION_RUNS builder runs per
        implementation chain (at most 2 correction cycles); exhaustion
        escalates to a human with full context. Correction-cycle facts chain
        causally: the next implementation.completed is caused by the
        rejecting audit fact.
        """

        data = audit_event.get("data", {})
        verdict = data.get("verdict")
        if verdict == "pass":
            self.log(
                "audit-pass-recorded",
                audit_event_id=audit_event["id"],
                implementation_event_id=implementation_event["id"],
            )
            return
        if verdict != "reject":
            self.log(
                "audit-outcome-unexpected",
                audit_event_id=audit_event["id"],
                verdict=verdict,
            )
            return

        try:
            scanned = self._scan_bus_events()
            documents = [
                getattr(item, "document", item)
                for item in scanned
                if isinstance(getattr(item, "document", item), dict)
            ]
            chain = resolve_implementation_chain(implementation_event, documents)
        except Exception as error:
            self.log(
                "audit-correction-chain-error",
                audit_event_id=audit_event["id"],
                error=f"{type(error).__name__}: {error}",
            )
            return

        implementation_count = int(chain["implementation_count"])
        pitch_event = chain["pitch_event"]
        findings = str(data.get("findings", "")).strip()
        branch = str(implementation_event.get("data", {}).get("branch", ""))
        if implementation_count < MAX_IMPLEMENTATION_RUNS:
            correction = {
                "findings": findings,
                # MP-29 observability: every correction dispatch carries an
                # explicit feedback kind so retained state distinguishes
                # semantic audit rejects from CI failures and merge conflicts.
                # The delivery prompt router treats this kind as the semantic
                # correction prompt.
                "feedback_kind": "audit-reject",
                "audit_event_id": audit_event["id"],
                "implementation_event_id": implementation_event["id"],
                "branch": branch,
                "cycle": implementation_count,
                "causation_event": audit_event,
            }
            record, created = self.store.add_correction_record(
                key_event_id=str(audit_event["id"]),
                triggering_event=pitch_event,
                correction=correction,
                now=self._now(),
            )
            self.log(
                "correction-dispatch-created" if created else "correction-dispatch-deduplicated",
                audit_event_id=audit_event["id"],
                implementation_event_id=implementation_event["id"],
                correction_cycle=implementation_count,
                continuation_branch=branch,
                record_event_id=record["event_id"],
            )
            return

        # Budget exhausted: exactly one escalation to a human with full context.
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=audit_event,
            subject=f"audit-correction-budget-exhausted/{implementation_event['id']}",
            data={
                "summary": "Audit correction budget exhausted: implementation still rejected after maximum builder runs",
                "context": (
                    f"Implementation chain rooted at pitch {pitch_event['id']} exhausted its correction budget: "
                    f"{implementation_count} builder runs (maximum {MAX_IMPLEMENTATION_RUNS}) and the latest audit "
                    f"{audit_event['id']} still rejects the delivery. Latest findings: {findings} "
                    f"Branch: {branch}. Repository: {implementation_event.get('data', {}).get('repository')}. "
                    "The correction loop is bounded; no further automated corrections will be attempted."
                ),
                "options": [
                    "review the pull request and findings manually, then merge or close it as a human decision",
                    "reshape the pitch and approve a fresh one",
                    "abandon this work item",
                ],
            },
        )
        request, metadata, created = self.publish_intervention_event_once(request)
        log_fields = {
            "audit_event_id": audit_event["id"],
            "implementation_event_id": implementation_event["id"],
            "implementation_count": implementation_count,
            "intervention_request_id": request["id"],
        }
        if created:
            log_fields.update({"topic": metadata.topic, "partition": metadata.partition, "offset": metadata.offset})
        else:
            log_fields["publication"] = "deduplicated-existing-causal-intervention"
        self.log("audit-correction-budget-exhausted", **log_fields)

    def publish_probe_escalation(
        self,
        triggering_event: dict[str, Any],
        record: dict[str, Any],
        failure: str,
        probe_evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish exactly one human escalation for model-probe exhaustion.

        This is evidence of provider/model incapacity, not actor failure: the
        reason string ``model probe failed`` is distinct so operators can tell
        deployment-level incapacity apart from ordinary retries-exhausted
        escalations at a glance.
        """

        escalation_key = str(record["event_id"])
        probe_detail = ""
        if isinstance(probe_evidence, dict):
            probe_error = probe_evidence.get("error")
            probe_model = probe_evidence.get("model")
            if probe_model:
                probe_detail += f" Probe model: {probe_model}."
            if probe_error:
                probe_detail += f" Final probe evidence: {probe_error}."
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=triggering_event,
            subject=f"dispatcher-model-probe-exhaustion/{escalation_key}",
            data={
                "summary": PROBE_ESCALATION_REASON,
                "context": (
                    f"Dispatch record {escalation_key} driven by triggering event {triggering_event['id']} "
                    f"of type {triggering_event['type']} never started: the model probe failed through its "
                    "entire bounded backoff budget (three probe cycles), which is evidence the deployed "
                    "provider endpoint or model is not serving. No bounded attempt budget was consumed."
                    f"{probe_detail}"
                ),
                "options": [
                    "approve re-dispatch of the original triggering event",
                    "abandon this work item",
                ],
            },
        )
        request, metadata, created = self.publish_intervention_event_once(request)
        if created:
            self.log(
                "intervention-request-published",
                intervention_request_id=request["id"],
                triggering_event_id=triggering_event["id"],
                reason=PROBE_ESCALATION_REASON,
                topic=metadata.topic,
                partition=metadata.partition,
                offset=metadata.offset,
            )
        else:
            self.log(
                "intervention-request-publication-deduplicated",
                intervention_request_id=request["id"],
                triggering_event_id=triggering_event["id"],
            )
        return request

    def _apply_model_probe_failure(self, record: dict[str, Any], result: JobResult, *, attempt: int) -> str:
        """Hold or escalate a job whose model probe failed before any launch.

        Probe wait time never consumes the bounded attempt budget: the
        record's ``attempts`` counter is rolled back to its pre-execution
        value and probe cycles are accounted in the separate
        ``model_probe_failures`` field. The hold itself is scheduled state
        (visible in dispatcher state and heartbeats through the ordinary
        ``job-launching``/``retry-scheduled`` log stream) with its own
        bounded backoff progression; after the probe backoff budget is
        exhausted the chain escalates to a human with the distinct
        ``model probe failed`` reason.
        """

        key = str(record["event_id"])
        # ``record`` is the store's live dict and already carries the
        # incremented attempt counter from the launch preamble above; the
        # pre-launch budget is exactly one less.
        prior_attempts = max(0, attempt - 1)
        probe_failures = int(record.get("model_probe_failures", 0)) + 1
        failure = str(result.error or PROBE_ESCALATION_REASON)
        probe_evidence = None
        try:
            import json as _json

            log_details = _json.loads(Path(result.log_path).read_text(encoding="utf-8"))
            if isinstance(log_details.get("model_probe"), dict):
                probe_evidence = log_details["model_probe"]
        except Exception:
            probe_evidence = None
        if probe_failures >= len(PROBE_BACKOFF_SECONDS):
            # Probe backoff budget exhausted: the provider/model is
            # mechanically evidenced as not serving. Escalate exactly once
            # with the distinct incapacity reason; never retry blindly.
            request = self.publish_probe_escalation(
                record["triggering_event"], record, failure, probe_evidence=probe_evidence
            )
            self.store.update_record(
                key,
                status="escalated",
                attempts=prior_attempts,
                model_probe_failures=probe_failures,
                last_failure=failure,
                intervention_request_id=request["id"],
            )
            self.heartbeat.clear_probe_hold()
            self.log(
                "job-escalated-terminal",
                triggering_event_id=key,
                attempt=prior_attempts,
                job_id=result.job_id,
                intervention_request_id=request["id"],
                model_probe_failures=probe_failures,
                reason=PROBE_ESCALATION_REASON,
                log_path=str(result.log_path),
            )
            return "escalated"
        backoff = PROBE_BACKOFF_SECONDS[probe_failures - 1]
        next_attempt = self._now() + backoff
        self.store.update_record(
            key,
            status="scheduled",
            attempts=prior_attempts,
            model_probe_failures=probe_failures,
            next_attempt_at=next_attempt,
            last_failure=failure,
        )
        self.heartbeat.note_probe_hold(key, failures=probe_failures, next_probe_at=next_attempt)
        self.heartbeat.maybe_emit()
        self.log(
            "model-probe-hold",
            triggering_event_id=key,
            model_probe_failures=probe_failures,
            job_id=result.job_id,
            next_probe_in_seconds=backoff,
            next_attempt_at=next_attempt,
            attempt_budget_consumed=False,
        )
        return "probe-hold"

    def execute_record(self, record: dict[str, Any]) -> str:
        triggering_event = record["triggering_event"]
        cancellation = self._cancellation_covering(triggering_event)
        if cancellation is not None:
            # Boundary check within the trigger-evaluation decision point: an
            # operator-cancelled chain never launches further jobs, whether the
            # cancellation predates the first launch or arrived mid-chain.
            return self._apply_cancellation_terminal(record, cancellation, boundary="pre-launch")
        actor = self.catalog.actor_for_type(triggering_event["type"])
        if actor is None:
            raise DispatcherError(
                f"catalog no longer contains an actor for persisted trigger type {triggering_event['type']!r}; failing closed"
            )
        # MP-35 pre-execution terminal chain truth. This is the fold point
        # for post-resolution redispatch and restart-resumed scheduling: a
        # redispatch/retry must verify the original work is STILL incomplete
        # before re-triggering. A chain whose delivery already merged, whose
        # escalation is still unresolved, or whose intervention was abandoned
        # is history — the record folds to its terminal status instead of
        # re-executing zombie work. Genuinely incomplete work falls through
        # and is re-driven exactly as before.
        terminal = self._terminal_chain_truth(triggering_event)
        if terminal is not None:
            terminal_fact = terminal["terminal_fact"]
            reason = str(terminal["terminal_reason"])
            if reason == "chain-escalation-unresolved":
                self.store.update_record(
                    str(record["event_id"]),
                    status="escalated",
                    intervention_request_id=terminal_fact.get("id"),
                    last_failure="chain escalation already exists on the bus; folded without re-execution",
                )
            elif reason == "chain-already-merged":
                self.store.update_record(
                    str(record["event_id"]),
                    status="succeeded",
                    completion_event_id=terminal_fact.get("id"),
                    last_failure=None,
                    already_integrated=True,
                )
            else:
                self.store.update_record(
                    str(record["event_id"]),
                    status="abandoned",
                    last_failure="chain intervention resolved as abandonment; folded without re-execution",
                )
            self.log(
                "job-folded-terminal-chain-truth",
                triggering_event_id=record["event_id"],
                terminal_reason=reason,
                terminal_fact_id=terminal_fact.get("id"),
                terminal_fact_type=terminal_fact.get("type"),
            )
            return "folded-terminal-chain"
        attempt = int(record.get("attempts", 0)) + 1
        self.store.update_record(
            str(record["event_id"]),
            status="running",
            attempts=attempt,
        )
        self.log(
            "job-launching",
            triggering_event_id=record["event_id"],
            attempt=attempt,
            actor=actor.catalog_identity,
        )
        self.heartbeat.clear_probe_hold()
        self.heartbeat.note_job_started(f"{record['event_id']}-attempt-{attempt}")
        try:
            result, delivery_receipt = self._run_job_lifecycle(actor, triggering_event, attempt=attempt, record=record)
        finally:
            self.heartbeat.note_job_finished()
            self.heartbeat.maybe_emit()
        if (
            actor.merger is not None
            and isinstance(delivery_receipt, dict)
            and delivery_receipt.get("merger_outcome")
        ):
            return self._finalize_merger_record(record, delivery_receipt, attempt)
        completion = None
        verification_error = None
        if job_execution_succeeded(result):
            try:
                # The expected causation of the completion fact is the
                # record's own key: for root triggers it is the triggering
                # event id; for MP-15 correction dispatches it is the
                # rejecting audit event id the correction is caused by.
                # Gatekeeper verification must select the same EFFECTIVE
                # verdict the lifecycle reconciliation uses: a superseded
                # uncertain verdict (human-approved re-dispatch) sits earlier
                # in bus order than the fresh verdict the re-execution just
                # published, so plain first-match scanning would re-apply the
                # old escalation the human explicitly ordered beyond.
                if actor.gatekeeper is not None:
                    completion = self.scan_effective_gatekeeper_verdict(actor, causation_id=str(record["event_id"]))
                else:
                    completion = self.scan_completion(triggering_event, actor, causation_id=str(record["event_id"]))
            except Exception as error:
                verification_error = f"completion verification failed closed: {type(error).__name__}: {error}"
        if job_execution_succeeded(result) and completion is not None:
            self._refresh_cancellations()
            post_completion_cancellation = self._cancellation_covering(triggering_event)
            if post_completion_cancellation is not None:
                # Chain-progression boundary: the running job completed its
                # boundary naturally (never killed mid-execution), its output
                # fact is bus truth, but the chain does not continue. The
                # completion fact carries no downstream consequence: audit
                # triggers and gatekeeper transpositions are suppressed because
                # the terminal state is operator-cancelled.
                return self._apply_cancellation_terminal(
                    record, post_completion_cancellation, boundary="chain-progression"
                )
            gatekeeper_outcome: dict[str, Any] | None = None
            if actor.gatekeeper is not None:
                gatekeeper_outcome = self._apply_gatekeeper_outcome(triggering_event, completion, actor)
                if gatekeeper_outcome.get("gatekeeper_outcome") == "uncertain":
                    request = gatekeeper_outcome["intervention_request"]
                    self.store.update_record(
                        str(record["event_id"]),
                        status="escalated",
                        last_failure="intake gatekeeper returned uncertain; human intervention requested",
                        completion_event_id=completion["id"],
                        intervention_request_id=request["id"],
                    )
                    self.log(
                        "job-escalated-terminal",
                        triggering_event_id=record["event_id"],
                        attempt=attempt,
                        job_id=result.job_id,
                        completion_event_id=completion["id"],
                        intervention_request_id=request["id"],
                        gatekeeper_outcome="uncertain",
                        log_path=str(result.log_path),
                    )
                    return "escalated"
            self.store.update_record(
                str(record["event_id"]),
                status="succeeded",
                last_failure=None,
                completion_event_id=completion["id"],
            )
            self.log(
                "job-succeeded",
                triggering_event_id=record["event_id"],
                attempt=attempt,
                job_id=result.job_id,
                completion_event_id=completion["id"],
                log_path=str(result.log_path),
                gatekeeper_outcome=(gatekeeper_outcome or {}).get("gatekeeper_outcome") if actor.gatekeeper is not None else None,
                positive_pitch_event_id=str((gatekeeper_outcome or {}).get("pitch_event", {}).get("id"))
                if actor.gatekeeper is not None and isinstance((gatekeeper_outcome or {}).get("pitch_event"), dict)
                else None,
            )
            if actor.audit is not None:
                self._apply_audit_outcome(triggering_event, completion, delivery_receipt)
            return "succeeded"

        if verification_error is not None:
            # Completion verification is bus infrastructure, not actor behavior.
            # Retrying or escalating on an unreadable bus would falsify the
            # lifecycle, so degradation is loud and fail-closed.
            self.store.update_record(
                str(record["event_id"]),
                status="running",
                last_failure=verification_error,
            )
            raise DispatcherError(verification_error)
        if result.outcome == MODEL_PROBE_FAILED_OUTCOME:
            # Probe failure is evidence of provider/model incapacity, not
            # actor behavior. The job never started: the hold is scheduled
            # state with its own bounded backoff, and the bounded attempt
            # budget is rolled back so probe wait never consumes it.
            return self._apply_model_probe_failure(record, result, attempt=attempt)
        failure = self._failure_outcome(result)
        if result.error:
            failure += f": {result.error}"
        if result.outcome == "agent-escalated":
            # Escalation-terminal semantics: the mediated intervention fact is
            # already on the bus (exactly one per escalation); the record
            # becomes terminally escalated — never retried, never re-dispatched
            # except through the human resolution path.
            self.store.update_record(
                str(record["event_id"]),
                status="escalated",
                last_failure=failure,
                intervention_request_id=result.mediated_escalation_id,
            )
            self.log(
                "job-escalated-terminal",
                triggering_event_id=record["event_id"],
                attempt=attempt,
                job_id=result.job_id,
                intervention_request_id=result.mediated_escalation_id,
                log_path=str(result.log_path),
            )
            return "escalated"
        self.log(
            "job-failed",
            triggering_event_id=record["event_id"],
            attempt=attempt,
            failure=failure,
            job_id=result.job_id,
            log_path=str(result.log_path),
        )
        if attempt >= 3:
            log_paths = sorted(
                str(path)
                for path in self.config.job_log_root.glob(f"{triggering_event['id']}-attempt-*.json")
            )
            current_log = str(result.log_path)
            if current_log not in log_paths:
                log_paths.append(current_log)
            request = self.publish_escalation(triggering_event, failure, log_paths, record=record)
            self.store.update_record(
                str(record["event_id"]),
                status="escalated",
                last_failure=failure,
                intervention_request_id=request["id"],
            )
            return "escalated"
        backoff = self.config.backoff_seconds[min(attempt - 1, 1)]
        next_attempt = self._now() + backoff
        self.store.update_record(
            str(record["event_id"]),
            status="scheduled",
            next_attempt_at=next_attempt,
            last_failure=failure,
        )
        self.log(
            "retry-scheduled",
            triggering_event_id=record["event_id"],
            failed_attempt=attempt,
            next_attempt_in_seconds=backoff,
            next_attempt_at=next_attempt,
        )
        return "retry-scheduled"

    def process_one_due_job(self) -> str:
        due = self.store.due_records(now=self._now())
        if not due:
            return "no-due-job"
        due.sort(key=lambda record: (float(record.get("next_attempt_at", 0)), str(record.get("event_id"))))
        return self.execute_record(due[0])

    def poll_once(self) -> str:
        try:
            message = self.consumer.poll(self.config.poll_seconds)
        except Exception as error:
            raise DispatcherError(f"broker consumption failed closed: {type(error).__name__}: {error}") from error
        if message is None:
            return "no-message"
        error = message.error()
        if error is not None:
            if error.code() == KafkaError._PARTITION_EOF:
                return "partition-eof"
            raise DispatcherError(f"broker consumption failed closed: {error}")
        try:
            self.heartbeat.note_consumed(offset=message.offset())
        except Exception:
            pass
        return self.handle_kafka_message(message)

    def run_forever(self, *, stop: Callable[[], bool] | None = None) -> None:
        self.startup_validate()
        # Emit immediately at startup: supervision must observe liveness from
        # the first bounded window, not only after one full cadence.
        self.heartbeat.maybe_emit(force=True)
        should_stop = stop or (lambda: False)
        while not should_stop():
            self.heartbeat.maybe_emit()
            self.poll_once()
            # Re-check the stop predicate between polling and due-job
            # execution: a drain requested by SIGTERM (delivered at any
            # bytecode boundary) must never launch a new job after it
            # starts, even when the signal arrives mid-iteration.
            if should_stop():
                break
            self.process_one_due_job()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._consumer is not None:
            try:
                self._consumer.close()
            except Exception:
                pass
        if self._publisher is not None:
            try:
                self._publisher.close()
            except Exception:
                pass
