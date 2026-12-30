"""MP-36 correction-cycle dispatch truthfulness: resilience-gap regression suite.

Journal 2026-12-30 04:00Z documents correction chain 16f58225 dying silently:
retry attempts burned by infrastructure failures, no exhaustion escalation ever
published, the record's intervention pointer still aimed at cycle one's resolved
intervention, and restart reconciliation blind to the stalled correction record.
The three cells of the approved pitch map to:

(1) retry exhaustion of a correction dispatch publishes a visible
    human-intervention escalation keyed by the correction record identity —
    never the shared pitch identity — and carries the correction context;
(2) escalation resolutions match the CURRENT correction cycle's intervention so
    the resolution re-arms the right record (cross-cycle intervention tracking);
(3) restart reconciliation covers escalated records whose resolution was lost to
    the interruption: redispatch-ordered resolutions re-arm the record,
    abandonment-ordered resolutions fold it terminally — never a silent stall.

Test doubles stay confined to the same external boundaries as the MP-35 suite
(repository acquisition, container runtime, network transport); dispatcher,
store, reconciliation, and event-construction paths run unmocked.
"""

from __future__ import annotations

import io
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events import construct_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.dispatcher import INTERVENTION_REQUESTED, INTERVENTION_RESOLVED
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_audit import audit_event, fixed_uuid, implementation_event, pitch_event
from tests.test_dispatcher_git import fake_context
from tests.test_mp25_ambiguous_publication import FakeMediator, InMemoryBus
from tests.test_mp25_redispatch_reconciliation import CleanBusPublisher, bus_events_of, resolution_for


def make_dispatcher(tmp: str, bus: InMemoryBus, publisher, runtime) -> Dispatcher:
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


class FailingRuntime:
    """Runtime boundary whose container executions always fail."""

    def __init__(self, tmp: str):
        self.tmp = tmp
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        self.calls.append({"attempt": attempt, "job_id": job_id})
        log = Path(self.tmp) / "job-logs" / f"runtime-{len(self.calls)}.json"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("{}", encoding="utf-8")
        return JobResult(
            job_id=job_id or f"fake-{attempt}",
            outcome="exit-error",
            exit_code=1,
            error="container infrastructure failure",
            log_path=log,
            started_at=100.0,
            finished_at=101.0,
        )


def correction_record(dispatcher: Dispatcher, pitch: dict, impl: dict, audit: dict, *, cycle: int = 1) -> dict:
    correction = {
        "findings": "offline test findings",
        "feedback_kind": "audit-reject",
        "audit_event_id": audit["id"],
        "implementation_event_id": impl["id"],
        "branch": "ai-factory/x",
        "cycle": cycle,
        "causation_event": audit,
    }
    record, created = dispatcher.store.add_correction_record(
        key_event_id=str(audit["id"]),
        triggering_event=pitch,
        correction=correction,
        now=100.0,
    )
    assert created
    return record


def git_boundaries(tmp: str):
    context = fake_context(Path(tmp) / "wd")
    return (
        unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator),
        unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
        unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context),
        unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"),
    )


class CorrectionExhaustionEscalationTest(unittest.TestCase):
    """Done criteria 1 and 3: a correction job that burns its retry budget
    escalates exactly like a normal dispatch — a visible intervention fact,
    keyed so the correction record can resolve-match it."""

    def test_exhausted_correction_publishes_escalation_and_binds_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            dispatcher = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(dispatcher, pitch, impl, reject)

            mediator_patch, secret_patch, prepare_patch, cleanup_patch = git_boundaries(tmp)
            with mediator_patch, secret_patch, prepare_patch, cleanup_patch:
                for _ in range(3):
                    record["next_attempt_at"] = 0.0
                    outcome = dispatcher.execute_record(record)

            self.assertEqual(outcome, "escalated")
            self.assertEqual(len(runtime.calls), 3, "three failed attempts before exhaustion")
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1, "exactly one visible exhaustion escalation fact")
            escalation = interventions[0]
            record = dispatcher.store.records[str(reject["id"])]
            self.assertEqual(record["status"], "escalated")
            self.assertEqual(
                record["intervention_request_id"],
                escalation["id"],
                "the correction record must point at the escalation it published, so resolution matching works",
            )
            # Correction context travels with the escalation: the operator sees
            # cycle, branch, and audit causation without archaeology.
            self.assertIn("correction-cycle", escalation["data"]["context"])
            self.assertIn("ai-factory/x", escalation["data"]["context"])
            self.assertIn(reject["id"], escalation["data"]["context"])
            # The escalation identity is keyed by the correction record (the
            # audit fact), never by the shared pitch: two correction cycles of
            # one chain can never share one escalation subject.
            self.assertEqual(escalation["subject"], f"dispatcher-retry-exhaustion/{reject['id']}")
            self.assertNotIn(pitch["id"], escalation["subject"])

    def test_correction_exhaustion_escalation_is_idempotent_across_restart(self):
        """A restart after the escalation lands must not duplicate the fact:
        subject/causation folding dedupes exactly like normal-chain escalations."""
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(first, pitch, impl, reject)
            mediator_patch, secret_patch, prepare_patch, cleanup_patch = git_boundaries(tmp)
            with mediator_patch, secret_patch, prepare_patch, cleanup_patch:
                for _ in range(3):
                    record["next_attempt_at"] = 0.0
                    first.execute_record(record)
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 1)

            # Restart: fresh process, same bus, same durable store. Re-running
            # the exhaustion publication path must dedupe to the bus fact.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            repeated = restarted.publish_escalation(
                pitch, "exit-error: container infrastructure failure", ["/tmp/log.json"],
                record=restarted.store.records[str(reject["id"])],
            )
            self.assertEqual(repeated["id"], bus_events_of(bus, INTERVENTION_REQUESTED)[0]["id"])
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 1, "no duplicate escalation across restart")


class CrossCycleInterventionTrackingTest(unittest.TestCase):
    """Cell 2: the dispatch record tracks the CURRENT cycle's intervention so a
    resolution matches and redispatches the right correction cycle — the
    45338c59/aa121e15 misbinding regression."""

    def test_resolution_of_current_cycle_intervention_redispatches_correction(self):
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            dispatcher = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(dispatcher, pitch, impl, reject)
            mediator_patch, secret_patch, prepare_patch, cleanup_patch = git_boundaries(tmp)
            with mediator_patch, secret_patch, prepare_patch, cleanup_patch:
                for _ in range(3):
                    record["next_attempt_at"] = 0.0
                    dispatcher.execute_record(record)

            escalation = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
            resolution = resolution_for(escalation, number=4101)
            bus.events.append(resolution)
            outcome = dispatcher.handle_event(resolution)
            self.assertEqual(
                outcome,
                "resolution-applied",
                "a resolution of the correction record's own escalation must match the record — never resolution-unmatched",
            )
            record = dispatcher.store.records[str(reject["id"])]
            self.assertEqual(record["status"], "scheduled", "redispatch re-arms the correction record")
            self.assertEqual(record["attempts"], 0)
            self.assertIsNone(record["intervention_request_id"])

    def test_historical_cycle_intervention_does_not_capture_current_record(self):
        """The live production corruption: the record must never end up pointing
        at cycle one's resolved intervention while cycle two is live. Simulate
        the record state after the fix: the current intervention binding is the
        record's own; a resolution of the HISTORICAL intervention must not
        redispatch it."""
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject1 = audit_event(3002, impl, verdict="reject", findings="cycle one findings")
            impl2 = implementation_event(3003, reject1)
            reject2 = audit_event(3004, impl2, verdict="reject", findings="cycle two findings")
            bus = InMemoryBus([pitch, impl, reject1, impl2, reject2])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            dispatcher = make_dispatcher(tmp, bus, publisher, runtime)

            # Cycle one's escalation exists on the bus and is resolved.
            cycle1_escalation = construct_event(
                type=INTERVENTION_REQUESTED,
                source="urn:ai-factory:producer:actor-dispatcher",
                actor="urn:ai-factory:actor:dispatcher",
                caused_by=reject1,
                subject=f"dispatcher-retry-exhaustion/{reject1['id']}",
                data={
                    "summary": "Automated actor retries exhausted",
                    "context": "cycle one escalation",
                    "options": ["approve re-dispatch of the original triggering event", "abandon this work item"],
                },
                id=fixed_uuid(4201),
                time="2026-01-02T03:04:08Z",
            )
            bus.events.append(cycle1_escalation)
            cycle1_resolution = resolution_for(cycle1_escalation, number=4202)
            bus.events.append(cycle1_resolution)

            # Cycle two's correction record is live work, escalated against its
            # OWN cycle-two escalation.
            record = correction_record(dispatcher, pitch, impl2, reject2, cycle=2)
            cycle2_escalation = construct_event(
                type=INTERVENTION_REQUESTED,
                source="urn:ai-factory:producer:actor-dispatcher",
                actor="urn:ai-factory:actor:dispatcher",
                caused_by=reject2,
                subject=f"dispatcher-retry-exhaustion/{reject2['id']}",
                data={
                    "summary": "Automated actor retries exhausted",
                    "context": "cycle two escalation",
                    "options": ["approve re-dispatch of the original triggering event", "abandon this work item"],
                },
                id=fixed_uuid(4203),
                time="2026-01-02T03:04:09Z",
            )
            bus.events.append(cycle2_escalation)
            dispatcher.store.update_record(
                str(reject2["id"]),
                status="escalated",
                intervention_request_id=cycle2_escalation["id"],
            )

            # Replaying cycle one's resolution must NOT match cycle two's record.
            outcome = dispatcher.handle_event(cycle1_resolution)
            self.assertEqual(outcome, "resolution-unmatched")
            record = dispatcher.store.records[str(reject2["id"])]
            self.assertEqual(record["status"], "escalated", "historical resolution must never re-arm the current cycle")
            self.assertEqual(record["intervention_request_id"], cycle2_escalation["id"])

            # But cycle two's own resolution DOES match and redispatch.
            cycle2_resolution = resolution_for(cycle2_escalation, number=4204)
            bus.events.append(cycle2_resolution)
            self.assertEqual(dispatcher.handle_event(cycle2_resolution), "resolution-applied")
            record = dispatcher.store.records[str(reject2["id"])]
            self.assertEqual(record["status"], "scheduled")


class RestartReconciliationOfStalledCorrectionsTest(unittest.TestCase):
    """Cell 3 / done criterion 2: restart reconciliation covers correction-cycle
    dispatch state — a resolution consumed by nobody because the dispatcher died
    is mechanically classified at restart, never silently stalled."""

    def test_restart_redispatches_correction_whose_resolution_was_lost(self):
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(first, pitch, impl, reject)
            mediator_patch, secret_patch, prepare_patch, cleanup_patch = git_boundaries(tmp)
            with mediator_patch, secret_patch, prepare_patch, cleanup_patch:
                for _ in range(3):
                    record["next_attempt_at"] = 0.0
                    first.execute_record(record)
            escalation = bus_events_of(bus, INTERVENTION_REQUESTED)[0]

            # The operator resolves ordering re-dispatch, then the dispatcher
            # dies BEFORE consuming the resolution — the exact live stall.
            resolution = resolution_for(escalation, number=4301)
            bus.events.append(resolution)

            # Restart: fresh process objects, durable store, bus as the only
            # cross-restart witness. Startup reconciliation must re-arm.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            restarted.reconcile_interrupted_records()
            record = restarted.store.records[str(reject["id"])]
            self.assertEqual(
                record["status"],
                "scheduled",
                "escalated correction with a resolved intervention must redispatch after restart — never silently stalled",
            )
            self.assertEqual(record["attempts"], 0)

    def test_restart_folds_correction_resolved_as_abandonment(self):
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(first, pitch, impl, reject)
            mediator_patch, secret_patch, prepare_patch, cleanup_patch = git_boundaries(tmp)
            with mediator_patch, secret_patch, prepare_patch, cleanup_patch:
                for _ in range(3):
                    record["next_attempt_at"] = 0.0
                    first.execute_record(record)
            escalation = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
            abandonment = construct_event(
                type=INTERVENTION_RESOLVED,
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                caused_by=escalation,
                data={"resolution": "abandoned as superseded", "chosen_option": "abandon this work item"},
                id=fixed_uuid(4302),
                time="2026-01-02T03:04:10Z",
            )
            bus.events.append(abandonment)

            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            restarted.reconcile_interrupted_records()
            record = restarted.store.records[str(reject["id"])]
            self.assertEqual(record["status"], "abandoned", "abandonment resolution is terminal even when consumed only at restart")
            self.assertEqual(restarted.process_one_due_job(), "no-due-job")

    def test_unresolved_correction_escalation_stays_parked_across_restart(self):
        """Truthfulness cuts both ways: an UNRESOLVED escalation is legitimately
        parked before the human; reconciliation must not invent work."""
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(first, pitch, impl, reject)
            mediator_patch, secret_patch, prepare_patch, cleanup_patch = git_boundaries(tmp)
            with mediator_patch, secret_patch, prepare_patch, cleanup_patch:
                for _ in range(3):
                    record["next_attempt_at"] = 0.0
                    first.execute_record(record)

            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            restarted.reconcile_interrupted_records()
            record = restarted.store.records[str(reject["id"])]
            self.assertEqual(record["status"], "escalated", "unresolved escalation remains parked before the human")
            self.assertEqual(restarted.process_one_due_job(), "no-due-job")
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 1, "no re-escalation spam across restart")

    def test_interrupted_correction_running_at_restart_resumes(self):
        """A correction dispatch killed mid-flight (status running, no output)
        resumes its persisted attempt budget rather than stalling."""
        with tempfile.TemporaryDirectory() as tmp:
            pitch = pitch_event(number=2001)
            impl = implementation_event(3001, pitch)
            reject = audit_event(3002, impl, verdict="reject", findings="hints missing")
            bus = InMemoryBus([pitch, impl, reject])
            publisher = CleanBusPublisher(bus)
            runtime = FailingRuntime(tmp)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            record = correction_record(first, pitch, impl, reject)
            first.store.update_record(str(reject["id"]), status="running", attempts=1)

            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            restarted.reconcile_interrupted_records()
            record = restarted.store.records[str(reject["id"])]
            self.assertEqual(record["status"], "scheduled", "interrupted correction resumes from persisted attempt budget")
            self.assertEqual(record["attempts"], 1)
            self.assertIn("interrupted", record["last_failure"])


if __name__ == "__main__":
    unittest.main()
