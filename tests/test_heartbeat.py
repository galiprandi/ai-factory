"""Offline regression tests for the MP-31 liveness heartbeat and supervisor.

Empirical done criteria coverage:

1. heartbeat emission continues across idle periods and during job execution,
   within bounded cadence;
2. simulated silence (heartbeat stopped) produces exactly one intervention
   request within the bounded window, and exactly one recovery resolution
   when heartbeats resume — no alert storms;
3. a bus publication failure never kills the emitter or the supervisor and
   never produces duplicate alerts once the broker recovers.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from ai_factory_events import validate_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.heartbeat import (
    DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    HEARTBEAT_EVENT_TYPE,
    HeartbeatEmitter,
)
from ai_factory_runtime.store import DispatcherStore

import sys

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from scripts.events.liveness_supervisor import run_supervisor  # noqa: E402


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


class FakePublisher:
    def __init__(self):
        self.published = []
        self.failures = 0

    def publish(self, event):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("broker unreachable")
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(self.published)})()

    def close(self):
        pass


class FakeRuntime:
    """Runtime double whose job execution pumps the progress callback."""

    def __init__(self, updates: int = 3):
        self.updates = updates

    def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **_kwargs):
        if progress_callback is not None:
            for _ in range(self.updates):
                progress_callback()
        return JobResult(
            job_id="fake-1",
            outcome="fact-missing",
            exit_code=1,
            error="synthetic failure",
            log_path=Path("/tmp/fake-job.json"),
            started_at=10.0,
            finished_at=11.0,
        )


class ControllableClock:
    def __init__(self, value: float = 1000.0):
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class HeartbeatEmitterTest(unittest.TestCase):
    def make_emitter(self, tmp: str, clock: ControllableClock, publisher=None, interval: float = 30.0):
        output = io.StringIO()
        emitter = HeartbeatEmitter(
            file_path=Path(tmp) / "heartbeat.json",
            interval_seconds=interval,
            publisher=publisher,
            now=clock,
            output=output,
        )
        return emitter, output

    def test_idle_heartbeat_is_healthy_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock()
            publisher = FakePublisher()
            emitter, _output = self.make_emitter(tmp, clock, publisher=publisher)
            # First emission is immediate (due because never emitted).
            self.assertTrue(emitter.maybe_emit())
            # Inside the cadence window no emission happens.
            clock.advance(DEFAULT_HEARTBEAT_INTERVAL_SECONDS - 1)
            self.assertFalse(emitter.maybe_emit())
            # At the cadence boundary the heartbeat fires again — the idle
            # factory heartbeats normally; idle is not silence.
            clock.advance(1.5)
            self.assertTrue(emitter.maybe_emit())
            document = json.loads((Path(tmp) / "heartbeat.json").read_text())
            self.assertEqual(document["status"], "idle")
            self.assertIsNone(document["active_job_id"])
            self.assertEqual(len(publisher.published), 2)
            for event in publisher.published:
                self.assertEqual(event["type"], HEARTBEAT_EVENT_TYPE)
                issues = validate_event(event)
                self.assertEqual(issues, [], f"heartbeat event must be contract-valid: {issues}")

    def test_busy_heartbeat_distinguishes_progress_from_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock()
            emitter, _output = self.make_emitter(tmp, clock)
            emitter.note_job_started("job-abc")
            self.assertTrue(emitter.maybe_emit(force=True))
            document = json.loads((Path(tmp) / "heartbeat.json").read_text())
            self.assertEqual(document["status"], "busy")
            self.assertEqual(document["active_job_id"], "job-abc")
            self.assertIsNotNone(document["active_job_started_at_unix"])
            emitter.note_job_finished()
            emitter.maybe_emit(force=True)
            document = json.loads((Path(tmp) / "heartbeat.json").read_text())
            self.assertEqual(document["status"], "idle")
            self.assertEqual(document["jobs_completed_in_window"], 1)

    def test_window_counter_resets_per_emission(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock()
            emitter, _output = self.make_emitter(tmp, clock)
            emitter.note_job_started("j1")
            emitter.note_job_finished()
            emitter.maybe_emit(force=True)
            emitter.maybe_emit(force=True)
            document = json.loads((Path(tmp) / "heartbeat.json").read_text())
            self.assertEqual(document["jobs_completed_in_window"], 0)

    def test_bus_publish_failure_never_kills_and_file_path_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock()
            publisher = FakePublisher()
            publisher.failures = 5
            emitter, output = self.make_emitter(tmp, clock, publisher=publisher)
            # Emission must not raise even though the bus path always fails.
            self.assertTrue(emitter.maybe_emit(force=True))
            document = json.loads((Path(tmp) / "heartbeat.json").read_text())
            self.assertEqual(document["component"], "actor-dispatcher")
            self.assertIn("heartbeat-bus-publish-failed", output.getvalue())

    def test_heartbeat_file_write_is_atomic_and_valid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock()
            emitter, _output = self.make_emitter(tmp, clock)
            emitter.maybe_emit(force=True)
            path = Path(tmp) / "heartbeat.json"
            # No torn temporary files remain beside the artifact.
            leftovers = [item.name for item in path.parent.iterdir() if item.name != path.name]
            self.assertEqual(leftovers, [])
            json.loads(path.read_text())


class DispatcherHeartbeatIntegrationTest(unittest.TestCase):
    def make_dispatcher(self, tmp: str, clock: ControllableClock, runtime=None):
        store = DispatcherStore(Path(tmp) / "dedup.json")
        output = io.StringIO()
        dispatcher = Dispatcher(
            DispatcherConfig(
                topic="ai-factory.smoke.v1",
                bootstrap_servers=("offline.invalid:9092",),
                backoff_seconds=(2.0, 4.0),
                state_path=Path(tmp) / "dedup.json",
                heartbeat_interval_seconds=30.0,
                heartbeat_path=Path(tmp) / "heartbeat.json",
            ),
            store=store,
            runtime=runtime or FakeRuntime(),
            consumer=object(),
            publisher=FakePublisher(),
            replay_scanner=lambda: iter(()),
            now=clock,
            output=output,
        )
        return dispatcher, output

    def test_busy_job_emits_heartbeats_through_progress_callback(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock()
            dispatcher, _output = self.make_dispatcher(tmp, clock)
            emitter = dispatcher.heartbeat
            emitted = []
            original = emitter.maybe_emit

            def recording_maybe_emit(*, force: bool = False) -> bool:
                result = original(force=force)
                if result:
                    emitted.append(clock.value)
                return result

            emitter.maybe_emit = recording_maybe_emit  # type: ignore[assignment]
            emitter.interval_seconds = 5.0

            from ai_factory_events import construct_event

            trigger = construct_event(
                type="ai_factory.contract_fixture.recorded.v1",
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                data={"fixture_label": "hb", "sequence_number": 1},
                id=fixed_uuid(4242),
                time="2026-01-02T03:04:05Z",
            )
            dispatcher.handle_event(trigger)

            def pumping_progress() -> None:
                # Simulate time passing between session updates, as real jobs do.
                clock.advance(6.0)
                dispatcher._heartbeat_progress()

            dispatcher.runtime = FakeRuntime()
            # Bypass the double's internal loop by calling the lifecycle with
            # a runtime that pumps through the real callback contract.
            class PumpingRuntime:
                def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **_kw):
                    for _ in range(4):
                        clock.advance(6.0)
                        if progress_callback is not None:
                            progress_callback()
                    return JobResult(
                        job_id="pump-1",
                        outcome="fact-missing",
                        exit_code=1,
                        error="synthetic",
                        log_path=Path("/tmp/fake.json"),
                        started_at=10.0,
                        finished_at=11.0,
                    )

            dispatcher.runtime = PumpingRuntime()
            dispatcher.process_one_due_job()
            # 24 seconds of job execution at a 5s cadence must produce
            # multiple mid-job heartbeats: a busy factory heartbeats normally.
            self.assertGreaterEqual(len(emitted), 2)
            document = json.loads((Path(tmp) / "heartbeat.json").read_text())
            self.assertIn(document["status"], {"idle", "busy"})


class LivenessSupervisorTest(unittest.TestCase):
    def write_heartbeat(self, path: Path, emitted_at: float) -> None:
        path.write_text(
            json.dumps(
                {
                    "component": "actor-dispatcher",
                    "emitted_at_unix": emitted_at,
                    "status": "idle",
                    "active_job_id": None,
                    "active_job_started_at_unix": None,
                    "last_consumed_offset": None,
                    "last_consumed_at_unix": None,
                    "jobs_completed_in_window": 0,
                }
            ),
            encoding="utf-8",
        )

    def test_silence_produces_exactly_one_intervention_then_one_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock(value=10_000.0)
            heartbeat_path = Path(tmp) / "heartbeat.json"
            state_path = Path(tmp) / "supervisor-state.json"
            self.write_heartbeat(heartbeat_path, 10_000.0)
            publisher = FakePublisher()
            output = io.StringIO()

            # Heartbeat goes silent: advance past the staleness window without
            # updating the file. The supervisor must publish exactly one
            # intervention across many checks of the same episode.
            clock.advance(200.0)

            def stop_after_three() -> bool:
                stop_after_three.calls += 1
                return stop_after_three.calls > 3

            stop_after_three.calls = 0
            alerts = run_supervisor(
                heartbeat_file=heartbeat_path,
                state_file=state_path,
                stale_seconds=120.0,
                check_seconds=0.01,
                topic="ai-factory.smoke.v1",
                publisher=publisher,
                now=clock,
                output=output,
                stop=stop_after_three,
            )
            self.assertEqual(alerts, 1)
            interventions = [e for e in publisher.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1)
            issues = validate_event(interventions[0])
            self.assertEqual(issues, [], f"intervention must be contract-valid: {issues}")
            self.assertIn("heartbeat is stale", interventions[0]["data"]["summary"])
            self.assertIn("no automatic remediation", interventions[0]["data"]["context"].lower())

            # Further cycles in the same episode publish nothing new.
            stop_after_three.calls = 0
            alerts = run_supervisor(
                heartbeat_file=heartbeat_path,
                state_file=state_path,
                stale_seconds=120.0,
                check_seconds=0.01,
                topic="ai-factory.smoke.v1",
                publisher=publisher,
                now=clock,
                output=output,
                stop=stop_after_three,
            )
            self.assertEqual(alerts, 0)
            self.assertEqual(len([e for e in publisher.published if e["type"].endswith("requested.v1")]), 1)

            # Recovery: fresh heartbeats resume; exactly one resolution caused
            # by the silence intervention is published, then the episode closes.
            self.write_heartbeat(heartbeat_path, clock.value)
            stop_after_three.calls = 0
            run_supervisor(
                heartbeat_file=heartbeat_path,
                state_file=state_path,
                stale_seconds=120.0,
                check_seconds=0.01,
                topic="ai-factory.smoke.v1",
                publisher=publisher,
                now=clock,
                output=output,
                stop=stop_after_three,
            )
            resolutions = [e for e in publisher.published if e["type"] == "ai_factory.human_intervention.resolved.v1"]
            self.assertEqual(len(resolutions), 1)
            self.assertEqual(resolutions[0].get("causationid"), interventions[0]["id"])
            issues = validate_event(resolutions[0])
            self.assertEqual(issues, [], f"resolution must be contract-valid: {issues}")

            # A NEW silence episode after recovery alerts again: dedup is per
            # episode, not forever.
            clock.advance(300.0)
            stop_after_three.calls = 0
            alerts = run_supervisor(
                heartbeat_file=heartbeat_path,
                state_file=state_path,
                stale_seconds=120.0,
                check_seconds=0.01,
                topic="ai-factory.smoke.v1",
                publisher=publisher,
                now=clock,
                output=output,
                stop=stop_after_three,
            )
            self.assertEqual(alerts, 1)
            interventions = [e for e in publisher.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 2)

    def test_fresh_heartbeat_never_alerts(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock(value=10_000.0)
            heartbeat_path = Path(tmp) / "heartbeat.json"
            self.write_heartbeat(heartbeat_path, 9_990.0)
            publisher = FakePublisher()
            output = io.StringIO()

            def stop_after_two() -> bool:
                stop_after_two.calls += 1
                return stop_after_two.calls > 2

            stop_after_two.calls = 0
            alerts = run_supervisor(
                heartbeat_file=heartbeat_path,
                state_file=Path(tmp) / "state.json",
                stale_seconds=120.0,
                check_seconds=0.01,
                topic="ai-factory.smoke.v1",
                publisher=publisher,
                now=clock,
                output=output,
                stop=stop_after_two,
            )
            self.assertEqual(alerts, 0)
            self.assertEqual(publisher.published, [])

    def test_broker_failure_during_alert_never_kills_supervisor(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = ControllableClock(value=10_000.0)
            heartbeat_path = Path(tmp) / "heartbeat.json"
            self.write_heartbeat(heartbeat_path, 9_000.0)
            publisher = FakePublisher()
            publisher.failures = 1
            output = io.StringIO()

            def stop_after_four() -> bool:
                stop_after_four.calls += 1
                return stop_after_four.calls > 4

            stop_after_four.calls = 0
            run_supervisor(
                heartbeat_file=heartbeat_path,
                state_file=Path(tmp) / "state.json",
                stale_seconds=120.0,
                check_seconds=0.01,
                topic="ai-factory.smoke.v1",
                publisher=publisher,
                now=clock,
                output=output,
                stop=stop_after_four,
            )
            # First publish failed, second cycle retried successfully — exactly
            # one alert total, no storm, no crash.
            interventions = [e for e in publisher.published if e["type"].endswith("requested.v1")]
            self.assertEqual(len(interventions), 1)
            self.assertIn("silence-alert-publish-failed", output.getvalue())


if __name__ == "__main__":
    unittest.main()
