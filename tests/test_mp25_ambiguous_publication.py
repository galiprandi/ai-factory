"""MP-25 correction fault-injection tests for ambiguous fact publication.

The injection is deliberately honest about the failure being tested: the
in-memory transport first appends the relevant verdict/pitch fact to bus
reality and only then raises the same class of acknowledgment-timeout error
the real publisher documents. The dispatcher's real retry, reconciliation, outcome-application,
store, and event-construction code paths then run unmocked. Test doubles are
confined to external boundaries that are not under test here (repository
acquisition, the container runtime, and the network transport itself).
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events.publishing import EventPublishError
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.dispatcher import PITCH_APPROVED
from ai_factory_runtime.gatekeeper import GatekeeperContext, VERDICT_FILENAME
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_gatekeeper import gatekeeper_actor, submission_event, verdict_event


class InMemoryBus:
    """Append-only bus reality shared by the publisher and replay scanner."""

    def __init__(self, initial=()):
        self.events = list(initial)

    def scan(self):
        return iter(list(self.events))


class AmbiguousOncePublisher:
    """Transport fault injector: first verdict write lands, then ack is lost."""

    def __init__(self, bus: InMemoryBus, *, land_before_error: bool = True):
        self.bus = bus
        self.published = []
        self.verdict_fault_pending = True
        self.land_before_error = land_before_error

    def publish(self, event):
        should_fault = event.get("type") == "ai_factory.intake.verdict_recorded.v1" and self.verdict_fault_pending
        if should_fault and not self.land_before_error:
            self.verdict_fault_pending = False
            raise EventPublishError("injected publication failure before any broker write")
        self.bus.events.append(event)
        self.published.append(event)
        if should_fault:
            self.verdict_fault_pending = False
            raise EventPublishError(
                "injected acknowledgment timeout after broker write; the publish outcome is unknown"
            )
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(self.bus.events)})()


class RecordingSemanticRuntime:
    """Runtime boundary that writes a real positive verdict artifact."""

    def __init__(self, tmp: str, artifact: dict):
        self.tmp = tmp
        self.artifact = artifact
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        self.calls.append({"attempt": attempt, "job_id": job_id})
        (delivery.workdir / VERDICT_FILENAME).write_text(json.dumps(self.artifact), encoding="utf-8")
        log = Path(self.tmp) / "job-logs" / f"runtime-{len(self.calls)}.json"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("{}", encoding="utf-8")
        return JobResult(
            job_id=job_id or f"runtime-{len(self.calls)}",
            outcome="exited",
            exit_code=0,
            error=None,
            log_path=log,
            started_at=100.0,
            finished_at=101.0,
            session_completed=True,
        )


class FakeMediator:
    def __init__(self, *, publisher, triggering_event, actor_urn):
        self.requests = []

    def start(self):
        return 18999

    def stop(self):
        pass


def make_correction_dispatcher(tmp: str, bus: InMemoryBus, publisher, runtime):
    return Dispatcher(
        DispatcherConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("offline.invalid:9092",),
            backoff_seconds=(2.0, 4.0),
            state_path=Path(tmp) / "dedup.json",
            job_log_root=Path(tmp) / "job-logs",
            workdir_root=Path(tmp) / "workdirs",
        ),
        store=DispatcherStore(Path(tmp) / "dedup.json"),
        runtime=runtime,
        consumer=object(),
        publisher=publisher,
        replay_scanner=bus.scan,
        now=lambda: 100.0,
        output=io.StringIO(),
    )


class AmbiguousPublicationFaultInjectionTest(unittest.TestCase):
    def make_context(self, tmp: str, submission: dict) -> GatekeeperContext:
        workdir = Path(tmp) / "intake-workdir"
        workdir.mkdir(exist_ok=True)
        return GatekeeperContext(
            workdir=workdir,
            repository="example/repository",
            base_branch="main",
            base_commit="0123456789abcdef0123456789abcdef01234567",
            submission_event=submission,
            mechanical_report={"input_characters": 20, "explicit_references": [], "hard_failures": []},
            prepare_receipt={"credential_scan": {"token_occurrences": 0}},
            prompt="prompt",
        )

    def test_ack_timeout_after_verdict_write_reconciles_bus_before_retry_and_emits_one_pitch(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7301)
            artifact = {
                "verdict": "buildable",
                "summary": "Concrete bounded change; repository evidence is sufficient.",
                "feedback": [],
                "reviewed_submission_id": submission["id"],
                "base_commit": "0123456789abcdef0123456789abcdef01234567",
            }
            bus = InMemoryBus([submission])
            publisher = AmbiguousOncePublisher(bus)
            runtime = RecordingSemanticRuntime(tmp, artifact)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)
            prepare_calls = []

            def prepare_boundary(*, triggering_event, job_id, workdir_root, secret):
                prepare_calls.append(job_id)
                return self.make_context(tmp, triggering_event)

            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", side_effect=prepare_boundary
            ), unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator):
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                first = dispatcher.process_one_due_job()
                self.assertEqual(first, "retry-scheduled")
                self.assertEqual(len(runtime.calls), 1)
                self.assertEqual(
                    sum(event.get("type") == "ai_factory.intake.verdict_recorded.v1" for event in bus.events),
                    1,
                    "the injected verdict write must already be bus reality even though publication looked failed",
                )

                # Directly execute the persisted retry path. This is the exact
                # method process_one_due_job uses once backoff expires; fixing
                # the clock is unnecessary for the concurrency property.
                record = dispatcher.store.records[submission["id"]]
                second = dispatcher.execute_record(record)

            self.assertEqual(second, "succeeded")
            self.assertEqual(len(runtime.calls), 1, "the semantic gatekeeper must not rerun after the landed verdict")
            self.assertEqual(len(prepare_calls), 1, "repository preparation must not rerun after bus reconciliation")
            verdicts = [event for event in bus.events if event.get("type") == "ai_factory.intake.verdict_recorded.v1"]
            pitches = [event for event in bus.events if event.get("type") == PITCH_APPROVED]
            self.assertEqual(len(verdicts), 1, "ambiguous publication must not produce a duplicate verdict")
            self.assertEqual(len(pitches), 1, "one submission may produce at most one positive-trigger pitch")
            self.assertEqual(pitches[0]["subject"], f"intake-build/{submission['id']}")
            record = dispatcher.store.records[submission["id"]]
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["completion_event_id"], verdicts[0]["id"])
            lifecycle_logs = sorted(Path(tmp).glob("job-logs/*attempt-2*.json"))
            self.assertTrue(lifecycle_logs, "retry reconciliation must leave a durable job log")
            self.assertIn(
                "gatekeeper-bus-reconciled-existing-verdict",
                lifecycle_logs[-1].read_text(encoding="utf-8"),
            )

    def test_publication_that_truly_failed_retries_once_and_still_emits_one_verdict_and_pitch(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7331)
            artifact = {
                "verdict": "buildable",
                "summary": "Concrete bounded change; repository evidence is sufficient.",
                "feedback": [],
                "reviewed_submission_id": submission["id"],
                "base_commit": "0123456789abcdef0123456789abcdef01234567",
            }
            bus = InMemoryBus([submission])
            publisher = AmbiguousOncePublisher(bus, land_before_error=False)
            runtime = RecordingSemanticRuntime(tmp, artifact)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def prepare_boundary(*, triggering_event, job_id, workdir_root, secret):
                return self.make_context(tmp, triggering_event)

            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", side_effect=prepare_boundary
            ), unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator):
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
                self.assertEqual(
                    sum(event.get("type") == "ai_factory.intake.verdict_recorded.v1" for event in bus.events),
                    0,
                    "this inverse injection must fail before the write reaches bus reality",
                )
                second = dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            self.assertEqual(second, "succeeded")
            self.assertEqual(len(runtime.calls), 2, "a verdict that truly never reached the bus must be retried")
            verdicts = [event for event in bus.events if event.get("type") == "ai_factory.intake.verdict_recorded.v1"]
            pitches = [event for event in bus.events if event.get("type") == PITCH_APPROVED]
            self.assertEqual(len(verdicts), 1)
            self.assertEqual(len(pitches), 1)

    def test_two_independent_positive_verdicts_share_one_submission_scoped_pitch_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7311)
            first_verdict = verdict_event(submission, "buildable", number=7312)
            second_verdict = verdict_event(submission, "buildable", number=7313)
            bus = InMemoryBus([submission, first_verdict, second_verdict])

            class Publisher:
                def __init__(self):
                    self.published = []

                def publish(self, event):
                    bus.events.append(event)
                    self.published.append(event)
                    return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(bus.events)})()

            publisher = Publisher()
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, unittest.mock.Mock())
            first = dispatcher._apply_gatekeeper_outcome(submission, first_verdict, gatekeeper_actor())
            second = dispatcher._apply_gatekeeper_outcome(submission, second_verdict, gatekeeper_actor())
            self.assertTrue(first["pitch_created"])
            self.assertFalse(second["pitch_created"])
            pitches = [event for event in bus.events if event.get("type") == PITCH_APPROVED]
            self.assertEqual(len(pitches), 1)
            self.assertEqual(pitches[0]["causationid"], first_verdict["id"])
            self.assertEqual(second["pitch_event"]["id"], first["pitch_event"]["id"])

    def test_ambiguous_positive_pitch_write_is_reused_when_outcome_reapplied(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7341)
            verdict = verdict_event(submission, "buildable", number=7342)
            bus = InMemoryBus([submission, verdict])

            class PitchAmbiguousPublisher:
                def __init__(self):
                    self.published = []
                    self.fault_pending = True

                def publish(self, event):
                    bus.events.append(event)
                    self.published.append(event)
                    if event.get("type") == PITCH_APPROVED and self.fault_pending:
                        self.fault_pending = False
                        raise EventPublishError(
                            "injected pitch acknowledgment timeout after broker write; the publish outcome is unknown"
                        )
                    return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(bus.events)})()

            publisher = PitchAmbiguousPublisher()
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, unittest.mock.Mock())
            with self.assertRaises(EventPublishError):
                dispatcher._apply_gatekeeper_outcome(submission, verdict, gatekeeper_actor())
            outcome = dispatcher._apply_gatekeeper_outcome(submission, verdict, gatekeeper_actor())
            pitches = [event for event in bus.events if event.get("type") == PITCH_APPROVED]
            self.assertFalse(outcome["pitch_created"])
            self.assertEqual(len(pitches), 1, "the landed ambiguous pitch write must be bus reality, not a second trigger")
            self.assertEqual(outcome["pitch_event"]["id"], pitches[0]["id"])

    def test_unverifiable_bus_reconciliation_fails_closed_before_agent_or_preparation(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7321)
            bus = InMemoryBus([submission])
            runtime = RecordingSemanticRuntime(tmp, {})
            dispatcher = make_correction_dispatcher(tmp, bus, AmbiguousOncePublisher(bus), runtime)

            def broken_scan():
                raise RuntimeError("injected replay failure")

            dispatcher._replay_scanner = broken_scan
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input"
            ) as prepare:
                result, receipt = dispatcher._run_gatekeeper_lifecycle(gatekeeper_actor(), submission, attempt=1)
            self.assertEqual(result.outcome, "completion-reconciliation-failed")
            self.assertIsNone(receipt)
            self.assertIn("refusing duplicate-risk execution", result.error)
            self.assertEqual(runtime.calls, [])
            prepare.assert_not_called()


if __name__ == "__main__":
    unittest.main()
