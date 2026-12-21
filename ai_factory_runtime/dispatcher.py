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
from ai_factory_github import AdapterError, PolicyViolationError, SecretUnavailableError, load_pat_secret
from ai_factory_runtime.catalog import ActorCatalog, ActorEntry, load_actor_catalog
from ai_factory_runtime.delivery import (
    DeliveryError,
    NonDeliveryError,
    cleanup_delivery,
    finalize_delivery,
    prepare_delivery,
)
from ai_factory_runtime.mediator import HelpRequestMediator
from ai_factory_runtime.routing import RoutingBlockError
from ai_factory_runtime.runtime import AcpDockerRuntime, JobResult, check_docker_available
from ai_factory_runtime.store import DispatcherStore, normalize_event_id, same_uuid

DISPATCHER_SOURCE = "urn:ai-factory:producer:actor-dispatcher"
DISPATCHER_ACTOR = "urn:ai-factory:actor:dispatcher"
RUNTIME_SOURCE = "urn:ai-factory:producer:actor-runtime"
INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED = "ai_factory.human_intervention.resolved.v1"
IMPLEMENTATION_COMPLETED = "ai_factory.implementation.completed.v1"
ALLOWED_DISPATCH_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC})


class DispatcherError(RuntimeError):
    """Visible dispatcher failure. Startup/operation fails closed rather than pretending health."""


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

    def handle_resolution(self, event: dict[str, Any]) -> bool:
        record = self.store.find_escalation_for_resolution(event)
        if record is None:
            return False
        redispatch_count = int(record.get("redispatch_count", 0)) + 1
        self.store.clear_for_redispatch(record, now=self._now())
        self.log(
            "intervention-resolution-applied",
            resolution_event_id=event["id"],
            triggering_event_id=record["event_id"],
            redispatch_count=redispatch_count,
        )
        return True

    def handle_event(self, event: dict[str, Any]) -> str:
        if event["type"] == INTERVENTION_RESOLVED:
            return "resolution-applied" if self.handle_resolution(event) else "resolution-unmatched"

        # Completion facts are caused consequences, not new stimuli. Actor
        # selection remains purely type-based once a root trigger is accepted.
        if "causationid" in event:
            return "caused-fact-ignored"
        actor = self.catalog.actor_for_type(event["type"])
        if actor is None:
            return "type-unmatched"
        record, created = self.store.add_trigger(event, now=self._now())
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
        if outcome in {"accepted", "deduplicated", "type-unmatched", "caused-fact-ignored", "resolution-applied", "resolution-unmatched"}:
            self.commit_message(message)
        return outcome

    def scan_completion(self, triggering_event: dict[str, Any], actor: ActorEntry) -> dict[str, Any] | None:
        if self._replay_scanner is not None:
            scanned = self._replay_scanner()
        else:
            scanned = replay_events(
                self.config.topic,
                bootstrap_servers=self.config.bootstrap_servers,
                timeout_seconds=10,
                contract=self.contract,
            )
        trigger_id = str(triggering_event["id"])
        expected = set(actor.expected_completion_fact_types)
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

    def _failure_outcome(self, result: JobResult) -> str:
        if result.outcome == "exited" and result.exit_code == 0:
            return "missing-expected-fact"
        return result.outcome

    def publish_escalation(self, triggering_event: dict[str, Any], failure: str, log_paths: list[str]) -> dict[str, Any]:
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=triggering_event,
            subject=f"dispatcher-retry-exhaustion/{triggering_event['id']}",
            data={
                "summary": "Automated actor retries exhausted",
                "context": (
                    f"Triggering event {triggering_event['id']} of type {triggering_event['type']} "
                    f"failed after three attempts. Final failure class: {failure}. "
                    f"Retained job logs: {', '.join(log_paths)}."
                ),
                "options": [
                    "approve re-dispatch of the original triggering event",
                    "abandon this work item",
                ],
            },
        )
        metadata = self.publisher.publish(request)
        self.log(
            "intervention-request-published",
            intervention_request_id=request["id"],
            triggering_event_id=triggering_event["id"],
            topic=metadata.topic,
            partition=metadata.partition,
            offset=metadata.offset,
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

    def _run_job_lifecycle(self, actor: ActorEntry, triggering_event: dict[str, Any], *, attempt: int) -> tuple[JobResult, dict[str, Any] | None]:
        """Run one job, wrapping git-enabled actors in the MP-14 delivery lifecycle.

        For git-enabled actors the lifecycle is: routing block parse (fail
        closed, never guesses) -> prepare_workdir through the MP-11 adapter ->
        mount and run the containerized agent -> credential re-scan ->
        inspect_diff -> push_branch -> open_pr -> mechanical completion
        emission. Every failure becomes a job failure outcome flowing into the
        unchanged retry/escalation machinery.
        """

        if actor.git is None:
            return self.runtime.run_job(actor, triggering_event, attempt=attempt), None

        event_key = str(triggering_event["id"])
        job_id = f"{event_key}-attempt-{attempt}-{uuid.uuid4().hex[:8]}"
        started = self._now()

        def pre_failure(outcome: str, error: str) -> tuple[JobResult, None]:
            log_path = self._write_lifecycle_failure_log(job_id, actor, triggering_event, attempt, outcome, error)
            finished = self._now()
            return JobResult(
                job_id=job_id,
                outcome=outcome,
                exit_code=None,
                error=error,
                log_path=log_path,
                started_at=started,
                finished_at=finished,
            ), None

        try:
            secret = load_pat_secret()
        except SecretUnavailableError as error:
            return pre_failure("secret-unavailable", str(error))
        try:
            context = prepare_delivery(
                actor=actor,
                triggering_event=triggering_event,
                job_id=job_id,
                workdir_root=self.config.workdir_root,
                secret=secret,
            )
        except RoutingBlockError as error:
            return pre_failure("routing-invalid", str(error))
        except (AdapterError, DeliveryError) as error:
            return pre_failure("prepare-failed", str(error))

        mediator = HelpRequestMediator(
            publisher=self.publisher,
            triggering_event=triggering_event,
            actor_urn=actor.actor_urn,
        )
        mediator_port = mediator.start()
        mediator_url = f"http://host.docker.internal:{mediator_port}/help"
        self.log(
            "git-job-prepared",
            triggering_event_id=event_key,
            attempt=attempt,
            job_id=job_id,
            repository=context.routing.target_repository,
            base_branch=context.routing.base_branch,
            delivery_branch=context.branch,
        )
        try:
            result = self.runtime.run_job(
                actor,
                triggering_event,
                attempt=attempt,
                delivery=context,
                mediator_url=mediator_url,
                job_id=job_id,
            )
        finally:
            mediator.stop()
        if mediator.requests:
            self.log(
                "builder-help-requests-mediated",
                triggering_event_id=event_key,
                job_id=job_id,
                requests=mediator.requests,
            )
        if not (result.outcome == "exited" and result.exit_code == 0):
            cleanup_delivery(context)
            return result, None
        try:
            receipt = finalize_delivery(context, secret=secret)
        except NonDeliveryError as error:
            cleanup_delivery(context)
            return replace(result, outcome="non-delivery", error=str(error)), None
        except PolicyViolationError as error:
            cleanup_delivery(context)
            return replace(result, outcome="policy-violation", error=str(error)), None
        except (AdapterError, DeliveryError) as error:
            cleanup_delivery(context)
            return replace(result, outcome="delivery-failed", error=str(error)), None

        completion = construct_event(
            type=IMPLEMENTATION_COMPLETED,
            source=RUNTIME_SOURCE,
            actor=actor.actor_urn,
            caused_by=triggering_event,
            subject=f"implementation/{event_key}",
            data={
                "outcome": "completed",
                "summary": (
                    "Mechanical delivery verified: agent-authored commits pushed to "
                    f"{receipt['repository']} branch {receipt['branch']} at commit "
                    f"{receipt['head_sha']}; pull request #{receipt['pull_request']['pr_number']} "
                    f"open at {receipt['pull_request']['pr_url']} "
                    f"(already_existed={receipt['pull_request']['already_existed']})."
                ),
                "repository": receipt["repository"],
                "branch": receipt["branch"],
                "commit": receipt["head_sha"],
            },
        )
        try:
            self.publisher.publish(completion)
        except Exception as error:
            cleanup_delivery(context)
            return replace(
                result,
                outcome="completion-emission-failed",
                error=f"delivery succeeded but completion fact publication failed: {type(error).__name__}: {error}",
            ), None
        receipt_path = result.log_path.with_suffix(".delivery.json")
        receipt_document = {
            "schema_version": 1,
            "job_id": job_id,
            "completion_event_id": completion["id"],
            "delivery": receipt,
        }
        receipt_path.write_text(
            json.dumps(receipt_document, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self.log(
            "git-delivery-completed",
            triggering_event_id=event_key,
            attempt=attempt,
            job_id=job_id,
            completion_event_id=completion["id"],
            branch=receipt["branch"],
            head_sha=receipt["head_sha"],
            pr_number=receipt["pull_request"]["pr_number"],
            pr_url=receipt["pull_request"]["pr_url"],
        )
        cleanup_delivery(context)
        return result, receipt

    def execute_record(self, record: dict[str, Any]) -> str:
        triggering_event = record["triggering_event"]
        actor = self.catalog.actor_for_type(triggering_event["type"])
        if actor is None:
            raise DispatcherError(
                f"catalog no longer contains an actor for persisted trigger type {triggering_event['type']!r}; failing closed"
            )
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
        result, delivery_receipt = self._run_job_lifecycle(actor, triggering_event, attempt=attempt)
        completion = None
        verification_error = None
        if result.outcome == "exited" and result.exit_code == 0:
            try:
                completion = self.scan_completion(triggering_event, actor)
            except Exception as error:
                verification_error = f"completion verification failed closed: {type(error).__name__}: {error}"
        if result.outcome == "exited" and result.exit_code == 0 and completion is not None:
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
            )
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
        failure = self._failure_outcome(result)
        if result.error:
            failure += f": {result.error}"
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
            request = self.publish_escalation(triggering_event, failure, log_paths)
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
        return self.handle_kafka_message(message)

    def run_forever(self, *, stop: Callable[[], bool] | None = None) -> None:
        self.startup_validate()
        should_stop = stop or (lambda: False)
        while not should_stop():
            self.poll_once()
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
