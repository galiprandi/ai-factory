"""Offline no-network tests for dispatcher state and failure semantics."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from ai_factory_events import construct_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.dispatcher import INTERVENTION_REQUESTED, INTERVENTION_RESOLVED
from ai_factory_runtime.store import DispatcherStore


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def trigger_event(number: int = 1001) -> dict:
    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"fixture_label": "fixture-dispatcher-offline", "sequence_number": 1},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


class FakeRuntime:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, progress_callback=None):
        self.calls.append((triggering_event["id"], attempt))
        outcome, exit_code = self.results.pop(0)
        path = Path(f"/tmp/fake-job-{attempt}.json")
        return JobResult(
            job_id=f"fake-{attempt}",
            outcome=outcome,
            exit_code=exit_code,
            error=None if exit_code == 0 else "fake failure",
            log_path=path,
            started_at=10.0,
            finished_at=11.0,
        )


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, event):
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 1})()


class DispatcherOfflineTest(unittest.TestCase):
    def make_dispatcher(self, tmp: str, runtime: FakeRuntime, scanned=(), now_value=100.0):
        store = DispatcherStore(Path(tmp) / "dedup.json")
        publisher = FakePublisher()
        output = io.StringIO()
        dispatcher = Dispatcher(
            DispatcherConfig(
                topic="ai-factory.smoke.v1",
                bootstrap_servers=("offline.invalid:9092",),
                backoff_seconds=(2.0, 4.0),
                state_path=Path(tmp) / "dedup.json",
            ),
            store=store,
            runtime=runtime,
            consumer=object(),
            publisher=publisher,
            replay_scanner=lambda: iter(scanned),
            now=lambda: now_value,
            output=output,
        )
        return dispatcher, publisher, output

    def test_type_matching_dedup_and_caused_completion_not_new_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, _publisher, _output = self.make_dispatcher(tmp, FakeRuntime([]))
            trigger = trigger_event()
            self.assertEqual(dispatcher.handle_event(trigger), "accepted")
            self.assertEqual(dispatcher.handle_event(trigger), "deduplicated")
            completion = dict(trigger)
            completion["id"] = fixed_uuid(1002)
            completion["causationid"] = trigger["id"]
            self.assertEqual(dispatcher.handle_event(completion), "caused-fact-ignored")

    def test_first_failure_uses_first_backoff_and_retains_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exit-error", 1)])
            dispatcher, _publisher, _output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["attempts"], 1)
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["next_attempt_at"], 102.0)

    def test_third_failure_publishes_intervention_and_resolution_clears_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0), ("exited", 0), ("exited", 0)])
            dispatcher, publisher, output = self.make_dispatcher(tmp, runtime)
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
            record = dispatcher.store.records[trigger["id"]]
            record["next_attempt_at"] = 100.0
            self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
            self.assertEqual(record["next_attempt_at"], 104.0)
            record["next_attempt_at"] = 100.0
            self.assertEqual(dispatcher.process_one_due_job(), "escalated")
            self.assertEqual(runtime.calls, [(trigger["id"], 1), (trigger["id"], 2), (trigger["id"], 3)])
            interventions = [event for event in publisher.published if event["type"] == INTERVENTION_REQUESTED]
            self.assertEqual(len(interventions), 1)
            request = interventions[0]
            self.assertEqual(request["type"], INTERVENTION_REQUESTED)
            self.assertEqual(request["causationid"], trigger["id"])
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "escalated")
            self.assertEqual(record["intervention_request_id"], request["id"])

            resolution = construct_event(
                type=INTERVENTION_RESOLVED,
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                caused_by=request,
                data={"resolution": "fixed offline", "chosen_option": "approve re-dispatch of the original triggering event"},
                id=fixed_uuid(1003),
                time="2026-01-02T03:04:06Z",
            )
            self.assertEqual(dispatcher.handle_event(resolution), "resolution-applied")
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["attempts"], 0)
            self.assertIsNone(record["intervention_request_id"])
            self.assertEqual(record["redispatch_count"], 1)
            resolution_logs = [
                json.loads(line)
                for line in output.getvalue().splitlines()
                if '"event": "intervention-resolution-applied"' in line
            ]
            self.assertEqual(resolution_logs[-1]["redispatch_count"], 1)

    def test_success_requires_expected_fact_caused_by_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            trigger = trigger_event()
            completion = construct_event(
                type="ai_factory.contract_fixture.recorded.v1",
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:fixture.echo",
                caused_by=trigger,
                data={"fixture_label": "fixture-echo-completion", "sequence_number": 2},
                id=fixed_uuid(1004),
                time="2026-01-02T03:04:06Z",
            )
            runtime = FakeRuntime([("exited", 0)])
            scans = {"count": 0}

            def dynamic_scans():
                scans["count"] += 1
                # The first causal-dedup scan happens when the input is
                # accepted, before the completion legitimately exists. Later
                # completion-verification scans see the published fact.
                return iter(() if scans["count"] == 1 else (completion,))

            dispatcher, _publisher, _output = self.make_dispatcher(tmp, runtime)
            dispatcher._replay_scanner = dynamic_scans
            dispatcher.handle_event(trigger)
            self.assertEqual(dispatcher.process_one_due_job(), "succeeded")
            self.assertEqual(dispatcher.store.records[trigger["id"]]["completion_event_id"], completion["id"])

    def test_process_one_due_job_launches_exactly_one_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exit-error", 1)])
            dispatcher, _publisher, _output = self.make_dispatcher(tmp, runtime)
            first = trigger_event(2001)
            second = trigger_event(2002)
            dispatcher.handle_event(first)
            dispatcher.handle_event(second)
            dispatcher.process_one_due_job()
            self.assertEqual(len(runtime.calls), 1)

    def test_completion_scan_infrastructure_error_fails_closed_without_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            store = DispatcherStore(Path(tmp) / "dedup.json")
            output = io.StringIO()

            scan_calls = {"count": 0}

            def broken_scan():
                scan_calls["count"] += 1
                if scan_calls["count"] == 1:
                    return iter(())
                raise RuntimeError("broker replay unavailable")

            dispatcher = Dispatcher(
                DispatcherConfig(
                    topic="ai-factory.smoke.v1",
                    bootstrap_servers=("offline.invalid:9092",),
                    backoff_seconds=(2.0, 4.0),
                    state_path=Path(tmp) / "dedup.json",
                ),
                store=store,
                runtime=runtime,
                consumer=object(),
                publisher=FakePublisher(),
                replay_scanner=broken_scan,
                now=lambda: 100.0,
                output=output,
            )
            trigger = trigger_event()
            dispatcher.handle_event(trigger)
            from ai_factory_runtime.dispatcher import DispatcherError
            with self.assertRaisesRegex(DispatcherError, "completion verification failed closed"):
                dispatcher.process_one_due_job()
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "running")
            self.assertIn("broker replay unavailable", record["last_failure"])



if __name__ == "__main__":
    unittest.main()
