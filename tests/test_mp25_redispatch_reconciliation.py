"""MP-25 round-2 correction fault-injection tests: verdict-terminal reconciliation.

The round-1 correction made bus-first reconciliation unconditional and thereby
swallowed human-approved re-dispatch of uncertain gatekeeper submissions: the
prior uncertain verdict short-circuited every redispatched execution back into
the same escalation. These tests reproduce exactly that scenario against the
real dispatcher/store/reconciliation/outcome machinery and prove the corrected
terminality distinction:

- positive/negative verdicts are terminal judgments: they always reconcile
  without re-execution;
- an uncertain verdict with no later human resolution also reconciles without
  re-execution (the ambiguous-publication retry protection is intact);
- an uncertain verdict whose intervention was subsequently resolved — the
  documented "provide guidance and approve re-dispatch of the original
  submission" option — is superseded and MUST re-execute.

The injection remains honest: resolution facts are appended to shared bus
reality exactly as the operator CLI would publish them, and the in-memory
transport faults only at the publication boundary under test.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events import construct_event
from ai_factory_events.publishing import EventPublishError
from ai_factory_runtime import JobResult
from ai_factory_runtime.dispatcher import INTERVENTION_REQUESTED, INTERVENTION_RESOLVED, PITCH_APPROVED
from ai_factory_runtime.gatekeeper import VERDICT_FILENAME

from tests.test_dispatcher_gatekeeper import gatekeeper_actor, submission_event
from tests.test_mp25_ambiguous_publication import (
    AmbiguousOncePublisher,
    FakeMediator,
    InMemoryBus,
    make_correction_dispatcher,
)

VERDICT_TYPE = "ai_factory.intake.verdict_recorded.v1"


def artifact_for(submission: dict, verdict: str) -> dict:
    feedback = []
    if verdict == "uncertain":
        feedback = [
            {
                "kind": "uncertainty",
                "message": "The boundary may or may not be sufficient depending on an unstated interpretation.",
                "action": "A human must choose the intended interpretation or ask the submitter to sharpen it.",
            }
        ]
    elif verdict == "not-buildable":
        feedback = [
            {
                "kind": "missing-requirement",
                "message": "The externally observable boundary is not specific enough.",
                "action": "Sharpen the exact behavior and acceptance evidence, then resubmit as a new causally linked intake submission.",
            }
        ]
    return {
        "verdict": verdict,
        "summary": "Offline redispatch reconciliation test verdict.",
        "feedback": feedback,
        "reviewed_submission_id": submission["id"],
        "base_commit": "0123456789abcdef0123456789abcdef01234567",
    }


class SequencedSemanticRuntime:
    """Runtime boundary writing a different real verdict artifact per call."""

    def __init__(self, tmp: str, artifacts: list[dict]):
        self.tmp = tmp
        self.artifacts = list(artifacts)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        self.calls.append({"attempt": attempt, "job_id": job_id})
        artifact = self.artifacts[min(len(self.calls), len(self.artifacts)) - 1]
        (delivery.workdir / VERDICT_FILENAME).write_text(json.dumps(artifact), encoding="utf-8")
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


class CleanBusPublisher:
    def __init__(self, bus: InMemoryBus):
        self.bus = bus
        self.published = []

    def publish(self, event):
        self.bus.events.append(event)
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(self.bus.events)})()


class SelectiveVerdictFaultPublisher:
    """Lands the Nth verdict write on the bus, then reports the ack as unknown."""

    def __init__(self, bus: InMemoryBus, *, fault_on_verdict_write: int):
        self.bus = bus
        self.published = []
        self.fault_on_verdict_write = fault_on_verdict_write
        self.verdict_writes = 0

    def publish(self, event):
        should_fault = False
        if event.get("type") == VERDICT_TYPE:
            self.verdict_writes += 1
            should_fault = self.verdict_writes == self.fault_on_verdict_write
        self.bus.events.append(event)
        self.published.append(event)
        if should_fault:
            raise EventPublishError("injected acknowledgment timeout after broker write; the publish outcome is unknown")
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(self.bus.events)})()


def make_context(tmp: str, submission: dict):
    from ai_factory_runtime.gatekeeper import GatekeeperContext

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


def resolution_for(intervention: dict, number: int) -> dict:
    return construct_event(
        type=INTERVENTION_RESOLVED,
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        caused_by=intervention,
        data={
            "resolution": "human guidance: the intended interpretation is the narrow reading",
            "chosen_option": "provide guidance and approve re-dispatch of the original submission",
        },
        id=str(__import__("uuid").UUID(int=number)),
        time="2026-01-02T03:04:07Z",
    )


def bus_events_of(bus: InMemoryBus, event_type: str) -> list[dict]:
    return [event for event in bus.events if event.get("type") == event_type]


class RedispatchReconciliationFaultInjectionTest(unittest.TestCase):
    def run_patched(self, dispatcher, tmp, submission, fn):
        with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
            "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", side_effect=lambda **kwargs: make_context(tmp, kwargs["triggering_event"])
        ), unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator):
            return fn()

    def test_human_redispatch_after_uncertain_resolution_reexecutes_gatekeeper(self):
        """The exact re-audit regression scenario: uncertain verdict lands, human
        resolves with re-dispatch approval, and the gatekeeper MUST execute again."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7401)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "buildable")]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = SequencedSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def first_cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                return dispatcher.process_one_due_job()

            self.assertEqual(self.run_patched(dispatcher, tmp, submission, first_cycle), "escalated")
            self.assertEqual(len(runtime.calls), 1)
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1)
            first_intervention_id = interventions[0]["id"]

            # The operator publishes the resolution to the bus exactly as the
            # resolution CLI would; the dispatcher then consumes it.
            resolution = resolution_for(interventions[0], number=7402)
            bus.events.append(resolution)
            self.assertEqual(dispatcher.handle_event(resolution), "resolution-applied")
            record = dispatcher.store.records[submission["id"]]
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["attempts"], 0)

            def redispatched():
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            outcome = self.run_patched(dispatcher, tmp, submission, redispatched)

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(
                len(runtime.calls),
                2,
                "human-approved re-dispatch must execute a fresh gatekeeper judgment; re-applying the superseded verdict is the rejected regression",
            )
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 2, "exactly one new verdict may be emitted by the redispatched execution")
            self.assertEqual(verdicts[0]["data"]["verdict"], "uncertain")
            self.assertEqual(verdicts[1]["data"]["verdict"], "buildable")
            self.assertNotEqual(verdicts[0]["id"], verdicts[1]["id"])
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 1, "no new intervention may appear once fresh judgment succeeds")
            self.assertEqual(
                bus_events_of(bus, INTERVENTION_REQUESTED)[0]["id"],
                first_intervention_id,
                "the old intervention must not be republished or extended",
            )
            pitches = bus_events_of(bus, PITCH_APPROVED)
            self.assertEqual(len(pitches), 1)
            record = dispatcher.store.records[submission["id"]]
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["completion_event_id"], verdicts[1]["id"])

    def test_ambiguous_uncertain_publication_without_human_reconciles_without_rerun(self):
        """Pure retry recovery: an uncertain verdict write that landed but whose
        ack was lost must reconcile WITHOUT re-execution — the verdict did land."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7411)
            artifacts = [artifact_for(submission, "uncertain")]
            bus = InMemoryBus([submission])
            publisher = AmbiguousOncePublisher(bus)
            runtime = SequencedSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                first = dispatcher.process_one_due_job()
                self.assertEqual(first, "retry-scheduled")
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            outcome = self.run_patched(dispatcher, tmp, submission, cycle)

            self.assertEqual(outcome, "escalated")
            self.assertEqual(len(runtime.calls), 1, "ambiguous uncertain publication must reconcile, not rerun the semantic judgment")
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 1)
            self.assertEqual(verdicts[0]["data"]["verdict"], "uncertain")
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1, "reconciled uncertainty must still reach the human-intervention machinery")
            record = dispatcher.store.records[submission["id"]]
            self.assertEqual(record["status"], "escalated")
            self.assertEqual(record["intervention_request_id"], interventions[0]["id"])
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 0)

    def test_ambiguous_negative_publication_reconciles_without_rerun(self):
        """Negative verdicts are terminal: ambiguous publication retries reconcile."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7421)
            artifacts = [artifact_for(submission, "not-buildable")]
            bus = InMemoryBus([submission])
            publisher = AmbiguousOncePublisher(bus)
            runtime = SequencedSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            outcome = self.run_patched(dispatcher, tmp, submission, cycle)

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 1)
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 1)
            self.assertEqual(verdicts[0]["data"]["verdict"], "not-buildable")
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 0)
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 0)
            self.assertEqual(dispatcher.store.records[submission["id"]]["status"], "succeeded")

    def test_ambiguous_verdict_after_redispatch_still_reconciles_without_third_run(self):
        """Matrix cell combining both protections: after a human-approved
        redispatch, the fresh execution's own ambiguously published verdict must
        still reconcile — redispatch bypasses only the SUPERSEDED verdict, not
        the retry protection of the new one."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7431)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "buildable")]
            bus = InMemoryBus([submission])
            # The first (uncertain) verdict publishes cleanly; the second
            # (post-redispatch buildable) verdict lands but its ack is lost.
            publisher = SelectiveVerdictFaultPublisher(bus, fault_on_verdict_write=2)
            runtime = SequencedSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def first_cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                return dispatcher.process_one_due_job()

            self.assertEqual(self.run_patched(dispatcher, tmp, submission, first_cycle), "escalated")
            intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
            resolution = resolution_for(intervention, number=7432)
            bus.events.append(resolution)
            self.assertEqual(dispatcher.handle_event(resolution), "resolution-applied")

            def redispatched():
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            first_redispatch = self.run_patched(dispatcher, tmp, submission, redispatched)
            self.assertEqual(first_redispatch, "retry-scheduled", "the ambiguous second verdict write is an honest publication failure")
            self.assertEqual(len(runtime.calls), 2, "the redispatch itself must really execute")
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 2, "the second verdict write landed despite the lost ack")

            retry = self.run_patched(dispatcher, tmp, submission, redispatched)
            self.assertEqual(retry, "succeeded")
            self.assertEqual(
                len(runtime.calls),
                2,
                "the retry after the fresh ambiguous publication must reconcile, not execute a third semantic judgment",
            )
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 2)
            pitches = bus_events_of(bus, PITCH_APPROVED)
            self.assertEqual(len(pitches), 1)
            self.assertEqual(dispatcher.store.records[submission["id"]]["completion_event_id"], verdicts[1]["id"])

    def test_repeated_uncertain_generations_each_redispatch_reexecutes(self):
        """Two full uncertainty generations share one subject-idempotent
        intervention fact. Only bus ordering distinguishes which resolution
        supersedes which verdict: each human-approved redispatch must execute
        again, and the final buildable judgment terminates the loop."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7441)
            artifacts = [
                artifact_for(submission, "uncertain"),
                artifact_for(submission, "uncertain"),
                artifact_for(submission, "buildable"),
            ]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = SequencedSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def cycle():
                return dispatcher.process_one_due_job() if not dispatcher.store.records.get(submission["id"], {}).get("status") == "scheduled" else dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            def first():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                return dispatcher.process_one_due_job()

            self.assertEqual(self.run_patched(dispatcher, tmp, submission, first), "escalated")
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1)

            # First resolution: redispatch executes a fresh run that is uncertain again.
            resolution_one = resolution_for(interventions[0], number=7442)
            bus.events.append(resolution_one)
            self.assertEqual(dispatcher.handle_event(resolution_one), "resolution-applied")

            def second():
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            self.assertEqual(self.run_patched(dispatcher, tmp, submission, second), "escalated")
            self.assertEqual(len(runtime.calls), 2, "first redispatch must execute a fresh judgment")
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 2)
            self.assertEqual([v["data"]["verdict"] for v in verdicts], ["uncertain", "uncertain"])
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1, "the uncertainty intervention is subject-idempotent across generations")

            # Second resolution of the SAME intervention fact: redispatch must
            # still execute. Only ordering separates this resolution from the
            # one that produced generation two.
            resolution_two = resolution_for(interventions[0], number=7443)
            bus.events.append(resolution_two)
            self.assertEqual(dispatcher.handle_event(resolution_two), "resolution-applied")

            def third():
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            outcome = self.run_patched(dispatcher, tmp, submission, third)
            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 3, "second redispatch must execute again despite the shared intervention fact")
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 3)
            self.assertEqual(verdicts[2]["data"]["verdict"], "buildable")
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)
            self.assertEqual(dispatcher.store.records[submission["id"]]["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
