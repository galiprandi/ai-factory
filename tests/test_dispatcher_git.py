"""Offline tests for the MP-14 git-delivery lifecycle inside the dispatcher."""

from __future__ import annotations

import io
import tempfile
import unittest
import unittest.mock
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from ai_factory_events import construct_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.delivery import DeliveryContext, NonDeliveryError
from ai_factory_runtime.routing import RoutingBlockError, RoutingConfig
from ai_factory_runtime.store import DispatcherStore


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def pitch_event(number: int = 2001) -> dict:
    return construct_event(
        type="ai_factory.pitch.approved.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"title": "test pitch", "pitch_text": "pitch-body"},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


class FakeRuntime:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        self.calls.append({"attempt": attempt, "delivery": delivery is not None, "mediator_url": mediator_url, "job_id": job_id})
        outcome, exit_code = self.results.pop(0)
        return JobResult(
            job_id=job_id or f"fake-{attempt}",
            outcome=outcome,
            exit_code=exit_code,
            error=None,
            log_path=Path(tempfile.gettempdir()) / f"fake-git-job-{attempt}.json",
            started_at=10.0,
            finished_at=11.0,
        )


class MetadataRuntime(FakeRuntime):
    metadata = {"session/prompt": {"stopReason": "end_turn", "usage": {"inputTokens": 10, "harnessRaw": {"x": 1}}}}

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        result = super().run_job(actor, triggering_event, attempt=attempt, delivery=delivery, mediator_url=mediator_url, job_id=job_id)
        return replace(result, acp_session_metadata=self.metadata)


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, event):
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 1})()


def make_dispatcher(tmp: str, runtime, scanned=(), publisher=None):
    store = DispatcherStore(Path(tmp) / "dedup.json")
    pub = publisher or FakePublisher()
    dispatcher = Dispatcher(
        DispatcherConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("offline.invalid:9092",),
            backoff_seconds=(2.0, 4.0),
            state_path=Path(tmp) / "dedup.json",
            job_log_root=Path(tmp) / "job-logs",
            workdir_root=Path(tmp) / "workdirs",
        ),
        store=store,
        runtime=runtime,
        consumer=object(),
        publisher=pub,
        replay_scanner=lambda: iter(scanned),
        now=lambda: 100.0,
        output=io.StringIO(),
    )
    return dispatcher, pub


class FakeMediator:
    """Offline stand-in: the real HTTP transport is exercised in live evidence."""

    instances = []

    def __init__(self, *, publisher, triggering_event, actor_urn):
        self.requests = []
        self.actor_urn = actor_urn
        FakeMediator.instances.append(self)

    def start(self) -> int:
        return 18999

    def stop(self) -> None:
        pass


def mediator_patch():
    return unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator)


def fake_context(workdir: Path) -> DeliveryContext:
    return DeliveryContext(
        routing=RoutingConfig(target_repository="owner/repo", base_branch="main"),
        workdir=workdir,
        branch="ai-factory/x",
        actor_name="ai-factory-builder",
        actor_email="ai-factory-builder@ai-factory.local",
        base_sha="0" * 40,
        prepare_receipt={"credential_scan": {"token_occurrences": 0}},
    )


class GitLifecycleTest(unittest.TestCase):
    def test_routing_invalid_is_job_failure_and_no_container_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, _pub = make_dispatcher(tmp, runtime)
            trigger = pitch_event()
            dispatcher.handle_event(trigger)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch(
                     "ai_factory_runtime.dispatcher.prepare_delivery",
                     side_effect=RoutingBlockError("no block"),
                 ):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            self.assertEqual(runtime.calls, [])
            record = dispatcher.store.records[trigger["id"]]
            self.assertIn("routing-invalid", record["last_failure"])

    def test_non_delivery_failure_flows_into_retry_without_completion_emission(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            trigger = pitch_event()
            dispatcher.handle_event(trigger)
            context = fake_context(Path(tmp) / "wd")
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
                 unittest.mock.patch(
                     "ai_factory_runtime.dispatcher.finalize_delivery",
                     side_effect=NonDeliveryError("nothing committed"),
                 ):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            self.assertEqual(len(runtime.calls), 1)
            self.assertTrue(runtime.calls[0]["delivery"])
            self.assertIn("host.docker.internal", runtime.calls[0]["mediator_url"])
            record = dispatcher.store.records[trigger["id"]]
            self.assertIn("non-delivery", record["last_failure"])
            completions = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"]
            self.assertEqual(completions, [])

    def test_verified_delivery_emits_mechanical_completion_caused_by_pitch(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            trigger = pitch_event()
            dispatcher.handle_event(trigger)
            context = fake_context(Path(tmp) / "wd")
            receipt = {
                "repository": "owner/repo",
                "branch": "ai-factory/x",
                "head_sha": "abc123",
                "pull_request": {"pr_number": 7, "pr_url": "https://example.test/pr/7", "already_existed": False},
                "push": {"pushed": True},
                "diff_report": {"summary": {"commit_count": 1}},
                "credential_rescan": {"token_occurrences": 0},
            }
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.finalize_delivery", return_value=receipt):
                # scan sees nothing yet: the completion emission happens inside the lifecycle,
                # so make the scanner dynamic over the publisher.
                dispatcher._replay_scanner = lambda: iter(
                    type("Item", (), {"document": event})() for event in pub.published
                )
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            completions = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"]
            self.assertEqual(len(completions), 1)
            completion = completions[0]
            self.assertEqual(completion["causationid"], trigger["id"])
            self.assertEqual(completion["correlationid"], trigger["correlationid"])
            self.assertEqual(completion["data"]["outcome"], "completed")
            self.assertEqual(completion["data"]["repository"], "owner/repo")
            self.assertEqual(completion["data"]["branch"], "ai-factory/x")
            self.assertEqual(completion["data"]["commit"], "abc123")
            self.assertIn("https://example.test/pr/7", completion["data"]["summary"])
            self.assertIn("#7", completion["data"]["summary"])
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "succeeded")
            # The delivery receipt artifact was written next to the job log.
            receipt_path = Path(tempfile.gettempdir()) / "fake-git-job-1.delivery.json"
            # receipt path derives from the fake runtime log path suffix swap
            self.assertTrue(receipt_path.exists())
            self.assertNotIn("acp_session_metadata", completion["data"])

    def test_raw_acp_metadata_is_inlined_verbatim_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = MetadataRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            trigger = pitch_event()
            dispatcher.handle_event(trigger)
            context = fake_context(Path(tmp) / "wd")
            receipt = {
                "repository": "owner/repo",
                "branch": "ai-factory/x",
                "head_sha": "abc123",
                "pull_request": {"pr_number": 7, "pr_url": "https://example.test/pr/7", "already_existed": False},
                "push": {"pushed": True},
                "diff_report": {"summary": {"commit_count": 1}},
                "credential_rescan": {"token_occurrences": 0},
            }
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.finalize_delivery", return_value=receipt):
                dispatcher._replay_scanner = lambda: iter(
                    type("Item", (), {"document": event})() for event in pub.published
                )
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            completion = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"][0]
            self.assertEqual(completion["data"]["acp_session_metadata"], MetadataRuntime.metadata)
            self.assertEqual(
                completion["data"]["acp_session_metadata"]["session/prompt"]["usage"],
                {"inputTokens": 10, "harnessRaw": {"x": 1}},
            )


if __name__ == "__main__":
    unittest.main()


class EscalatingMediator(FakeMediator):
    """Stand-in for a job whose agent invoked request_human_help once."""

    def __init__(self, *, publisher, triggering_event, actor_urn):
        super().__init__(publisher=publisher, triggering_event=triggering_event, actor_urn=actor_urn)
        self.requests = [
            {
                "event_id": fixed_uuid(9999),
                "summary": "pitch impossible: requirements contradict each other",
                "topic": "t",
                "partition": 0,
                "offset": 1,
            }
        ]


def escalating_mediator_patch():
    return unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", EscalatingMediator)


class EscalationTerminalTest(unittest.TestCase):
    """Adjudicated MP-15 correction: mediated request_human_help escalation is
    terminal — never retried as non-delivery, exactly one intervention per chain."""

    def _run_escalating_job(self, tmp):
        runtime = FakeRuntime([("exited", 0), ("exited", 0)])
        dispatcher, pub = make_dispatcher(tmp, runtime)
        trigger = pitch_event()
        dispatcher.handle_event(trigger)
        context = fake_context(Path(tmp) / "wd")
        finalize_calls = []

        def fake_finalize(*args, **kwargs):
            finalize_calls.append(1)
            raise AssertionError("finalize_delivery must never run for an escalated job")

        with escalating_mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
             unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context), \
             unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
             unittest.mock.patch("ai_factory_runtime.dispatcher.finalize_delivery", side_effect=fake_finalize):
            outcome = dispatcher.process_one_due_job()
        return dispatcher, pub, runtime, trigger, outcome

    def test_mediated_escalation_is_terminal_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, pub, runtime, trigger, outcome = self._run_escalating_job(tmp)
            self.assertEqual(outcome, "escalated")
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "escalated")
            self.assertEqual(record["intervention_request_id"], fixed_uuid(9999))
            self.assertIn("agent-escalated", record["last_failure"])
            # terminal: no retry scheduled, so a second pass finds nothing due
            self.assertIsNone(dispatcher.store.due_records(now=10**9) or None)
            self.assertEqual(len(runtime.calls), 1)

    def test_escalated_record_never_redispatches_without_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, pub, runtime, trigger, outcome = self._run_escalating_job(tmp)
            # force time forward far beyond any backoff: still nothing due
            due = dispatcher.store.due_records(now=10**9)
            self.assertEqual(due, [])
            self.assertEqual(len(runtime.calls), 1)

    def test_escalation_supersedes_even_clean_exit_and_delivery(self):
        # the agent exited 0 but escalated: delivery must not be finalized,
        # no completion fact emitted, exactly zero additional interventions
        # published by the dispatcher itself (the mediator-published one is
        # host-side and not part of this harness's publisher).
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, pub, runtime, trigger, outcome = self._run_escalating_job(tmp)
            completions = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"]
            self.assertEqual(completions, [])
            escalations = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(escalations, [])

    def test_resolution_still_redispatches_escalated_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, pub, runtime, trigger, outcome = self._run_escalating_job(tmp)
            intervention = construct_event(
                type="ai_factory.human_intervention.requested.v1",
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                data={"summary": "s", "context": "c"},
                id=fixed_uuid(9999),
                time="2026-01-02T03:04:30Z",
            )
            resolution = construct_event(
                type="ai_factory.human_intervention.resolved.v1",
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                caused_by=intervention,
                data={"resolution": "guidance provided"},
                id=fixed_uuid(8888),
                time="2026-01-02T03:05:00Z",
            )
            applied = dispatcher.handle_event(resolution)
            self.assertEqual(applied, "resolution-applied")
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "scheduled")
            self.assertIsNone(record.get("intervention_request_id"))
