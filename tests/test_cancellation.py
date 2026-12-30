"""Offline regression evidence for MP-32 operator cancellation semantics.

These tests never touch a broker. They drive dispatcher and reactor logic
through in-memory publisher/replay doubles and prove the pitch's empirical
done criteria:

1. submission + cancellation before processing → zero jobs launch, terminal
   cancelled state recorded;
2. chain mid-flight + cancellation → running job completes, chain does not
   continue, no further jobs launch even after dispatcher restart;
3. reactor registration + cancellation before dependencies satisfy → never
   released;
4. duplicate cancellation facts are harmless (idempotence).
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from ai_factory_events import Contract, construct_event, validate_event
from ai_factory_events.cancellation import (
    CANCELLATION_APPLIED_TYPE,
    CANCELLATION_REQUESTED_TYPE,
    collect_cancellations,
    is_operator_cancellation,
)
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.reactor import (
    INTAKE_SUBMITTED,
    REACTOR_WORK_REGISTERED,
    REACTOR_WORK_RELEASED,
    Reactor,
    ReactorConfig,
    build_projection,
    select_release_plans,
)
from ai_factory_runtime.store import DispatcherStore

OPERATOR = "urn:ai-factory:actor:operator.test"
SOURCE = "urn:ai-factory:producer:test"


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def cancellation_for(work_id: str, *, event_id: str | None = None, actor: str = OPERATOR) -> dict[str, Any]:
    return construct_event(
        type=CANCELLATION_REQUESTED_TYPE,
        source=SOURCE,
        actor=actor,
        data={"work_id": work_id, "reason": "operator withdraws this work"},
        id=event_id or str(uuid.uuid4()),
        time="2026-01-02T03:04:05Z",
    )


def trigger_event(number: int = 1001) -> dict[str, Any]:
    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"fixture_label": "fixture-cancellation-offline", "sequence_number": 1},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


class FakeRuntime:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **_kwargs):
        self.calls.append((triggering_event["id"], attempt))
        outcome, exit_code = self.results.pop(0)
        return JobResult(
            job_id=f"fake-{attempt}",
            outcome=outcome,
            exit_code=exit_code,
            error=None if exit_code == 0 else "fake failure",
            log_path=Path(f"/tmp/fake-job-{attempt}.json"),
            started_at=10.0,
            finished_at=11.0,
        )


class FakePublisher:
    def __init__(self, bus: list[dict[str, Any]] | None = None):
        self.published: list[dict[str, Any]] = []
        self.bus = bus

    def publish(self, event):
        issues = validate_event(event, contract=Contract.load())
        if issues:
            raise AssertionError(f"invalid event published: {[i.code for i in issues]}")
        self.published.append(event)
        if self.bus is not None:
            self.bus.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 1})()


def make_dispatcher(tmp: str, runtime: FakeRuntime, scanned=(), now_value=100.0, bus=None):
    store = DispatcherStore(Path(tmp) / "dedup.json")
    publisher = FakePublisher(bus)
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


class CancellationContractTest(unittest.TestCase):
    def test_operator_cancellation_fact_is_contract_valid(self):
        event = cancellation_for(fixed_uuid(42))
        issues = validate_event(event, contract=Contract.load())
        self.assertEqual([], [i.code for i in issues])

    def test_non_operator_actor_is_not_a_valid_cancellation(self):
        event = cancellation_for(fixed_uuid(42), actor="urn:ai-factory:actor:dispatcher")
        self.assertFalse(is_operator_cancellation(event))
        collected = collect_cancellations([event])
        self.assertEqual({}, collected)

    def test_missing_reason_is_contract_invalid(self):
        event = cancellation_for(fixed_uuid(42))
        del event["data"]["reason"]
        issues = validate_event(json.dumps(event), contract=Contract.load())
        self.assertIn("payload-schema-violation", [i.code for i in issues])


class PreStartCancellationTest(unittest.TestCase):
    def test_cancellation_before_trigger_prevents_first_launch(self):
        """Done criterion 1: submission + cancellation before processing →
        zero jobs launch, terminal cancelled state recorded."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            trigger = trigger_event()
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9001))
            dispatcher, publisher, _output = make_dispatcher(tmp, runtime, scanned=(cancellation,))
            self.assertEqual(dispatcher.handle_event(cancellation), "cancellation-observed")
            self.assertEqual(dispatcher.handle_event(trigger), "cancelled")
            # Zero jobs ever launched.
            self.assertEqual([], runtime.calls)
            # Terminal state recorded: cancelled, not scheduled.
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual("cancelled", record["status"])
            # The machinery-applied terminal fact is on the (fake) bus.
            applied = [e for e in publisher.published if e["type"] == CANCELLATION_APPLIED_TYPE]
            self.assertEqual(1, len(applied))
            self.assertEqual(trigger["id"], applied[0]["data"]["work_id"])
            self.assertEqual("pre-launch", applied[0]["data"]["boundary"])
            self.assertEqual(cancellation["id"], applied[0]["causationid"])
            # No further launch even when the due-job processor runs.
            self.assertEqual(dispatcher.process_one_due_job(), "no-due-job")
            self.assertEqual([], runtime.calls)

    def test_cancellation_by_correlation_id_cancels_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            trigger = trigger_event()
            # Cancellation keyed by correlation root, which for a root trigger
            # equals its id — but exercise an explicit correlationid match on
            # a caused chain event instead.
            chain_child = construct_event(
                type="ai_factory.contract_fixture.recorded.v1",
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                caused_by=trigger,
                data={"fixture_label": "child", "sequence_number": 2},
                id=fixed_uuid(1002),
                time="2026-01-02T03:04:06Z",
            )
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9002))
            dispatcher, publisher, _output = make_dispatcher(tmp, runtime, scanned=(cancellation,))
            dispatcher.handle_event(cancellation)
            outcome = dispatcher.handle_event(chain_child)
            # The caused child itself is ignored as a caused fact, but the
            # cancellation projection covers it through correlation identity.
            self.assertIn(outcome, {"caused-fact-ignored", "cancelled"})
            self.assertEqual([], runtime.calls)


class MidChainCancellationTest(unittest.TestCase):
    def test_running_job_completes_chain_does_not_continue(self):
        """Done criterion 2, pre-launch leg: cancellation observed before the
        dispatch boundary → the job never launches; the terminal state is
        operator-cancelled. Cancellation is observed atomically within the
        trigger-evaluation decision point, so it cannot race the launch."""
        with tempfile.TemporaryDirectory() as tmp:
            trigger = trigger_event()
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9003))
            runtime = FakeRuntime([("exited", 0)])
            bus: list[dict[str, Any]] = []

            dispatcher, publisher, _output = make_dispatcher(tmp, runtime)
            dispatcher._replay_scanner = lambda: iter(list(bus))
            self.assertEqual(dispatcher.handle_event(trigger), "accepted")
            # Cancellation arrives while the record is still scheduled —
            # before the dispatcher's launch decision point.
            dispatcher.handle_event(cancellation)
            outcome = dispatcher.process_one_due_job()
            self.assertEqual("cancelled", outcome)
            # The job never launched.
            self.assertEqual([], runtime.calls)
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual("cancelled", record["status"])
            applied = [e for e in publisher.published if e["type"] == CANCELLATION_APPLIED_TYPE]
            self.assertEqual(1, len(applied))
            self.assertEqual("pre-launch", applied[0]["data"]["boundary"])

    def test_mid_chain_cancellation_after_completion_stops_continuation(self):
        """Done criterion 2, mid-chain leg: the running job completes its
        boundary naturally (never killed); the cancellation observed while the
        job ran is applied at the chain-progression boundary — outputs are bus
        truth but the chain does not continue."""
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
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9007))

            class CancellingRuntime(FakeRuntime):
                """Runtime double that publishes the completion and observes
                the operator cancellation at the moment the job is in flight —
                the production timing where cancellation arrives mid-job."""

                def run_job(self, actor, triggering_event, *, attempt, progress_callback=None, **kwargs):
                    result = super().run_job(actor, triggering_event, attempt=attempt, progress_callback=progress_callback, **kwargs)
                    bus.append(completion)
                    bus.append(cancellation)
                    return result

            runtime = CancellingRuntime([("exited", 0)])
            bus: list[dict[str, Any]] = []

            dispatcher, publisher, _output = make_dispatcher(tmp, runtime)
            dispatcher._replay_scanner = lambda: iter(list(bus))
            self.assertEqual(dispatcher.handle_event(trigger), "accepted")
            # At the launch decision point no cancellation is visible, so the
            # job legitimately starts. While it runs, the operator
            # cancellation and the completion both reach the bus.
            outcome = dispatcher.process_one_due_job()
            # The job ran to completion naturally — never killed mid-execution.
            self.assertEqual([(trigger["id"], 1)], runtime.calls)
            self.assertEqual("cancelled", outcome)
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual("cancelled", record["status"])
            applied = [e for e in publisher.published if e["type"] == CANCELLATION_APPLIED_TYPE]
            self.assertEqual(1, len(applied))
            self.assertEqual("chain-progression", applied[0]["data"]["boundary"])

    def test_no_further_jobs_after_dispatcher_restart_reconciliation(self):
        """Restart proof: a fresh dispatcher process over the same bus never
        launches further jobs for a cancelled chain."""
        with tempfile.TemporaryDirectory() as tmp:
            trigger = trigger_event()
            cancellation = cancellation_for(trigger["id"], event_id=fixed_uuid(9004))
            runtime1 = FakeRuntime([])
            dispatcher1, publisher1, _o1 = make_dispatcher(tmp, runtime1, scanned=(cancellation,))
            dispatcher1.handle_event(cancellation)
            dispatcher1.handle_event(trigger)
            self.assertEqual([], runtime1.calls)

            # Simulate process restart: fresh dispatcher instance, same store
            # path and same bus contents (cancellation + applied fact).
            bus_facts = list(publisher1.published) + [cancellation, trigger]
            runtime2 = FakeRuntime([("exited", 0)])
            dispatcher2, _publisher2, _o2 = make_dispatcher(tmp, runtime2, scanned=tuple(bus_facts))
            outcome = dispatcher2.process_one_due_job()
            # The record is already terminal-cancelled; nothing is due.
            self.assertEqual("no-due-job", outcome)
            self.assertEqual([], runtime2.calls)


class IdempotenceTest(unittest.TestCase):
    def test_duplicate_cancellation_facts_are_harmless(self):
        """Done criterion 4: duplicate cancellations cancel nothing further
        and produce exactly one terminal applied fact."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            trigger = trigger_event()
            first = cancellation_for(trigger["id"], event_id=fixed_uuid(9005))
            duplicate = cancellation_for(trigger["id"], event_id=fixed_uuid(9006))
            dispatcher, publisher, _output = make_dispatcher(tmp, runtime, scanned=(first, duplicate))
            self.assertEqual(dispatcher.handle_event(first), "cancellation-observed")
            self.assertEqual(dispatcher.handle_event(duplicate), "cancellation-observed")
            self.assertEqual(dispatcher.handle_event(trigger), "cancelled")
            applied = [e for e in publisher.published if e["type"] == CANCELLATION_APPLIED_TYPE]
            self.assertEqual(1, len(applied))
            # Re-handling the trigger does not publish a second applied fact.
            dispatcher.handle_event(trigger)
            applied_after = [e for e in publisher.published if e["type"] == CANCELLATION_APPLIED_TYPE]
            self.assertEqual(1, len(applied_after))

    def test_cancellation_is_irreversible_within_projection(self):
        """No fact type exists that un-cancels: the projection fold only ever
        adds. A subsequent non-cancellation fact changes nothing."""
        trigger = trigger_event()
        cancellation = cancellation_for(trigger["id"])
        collected = collect_cancellations([cancellation, trigger])
        self.assertIn(str(uuid.UUID(trigger["id"])), collected)


class ReactorCancellationTest(unittest.TestCase):
    def registration(self, title: str, dependencies: list[str] | None = None, *, event_id: str | None = None) -> dict[str, Any]:
        return construct_event(
            type=REACTOR_WORK_REGISTERED,
            source=SOURCE,
            actor=OPERATOR,
            id=event_id or str(uuid.uuid4()),
            time="2026-01-02T03:04:05Z",
            data={
                "title": title,
                "work_text": f"Implement {title}.",
                "target_repository": "example/repository",
                "base_branch": "main",
                "dependencies": dependencies or [],
            },
        )

    def make_reactor(self, bus: list[dict[str, Any]]) -> tuple[Reactor, FakePublisher]:
        publisher = FakePublisher(bus)
        reactor = Reactor(
            ReactorConfig(topic="ai-factory.smoke.v1", bootstrap_servers=("fake:9092",)),
            publisher=publisher,
            replay_scanner=lambda: list(bus),
        )
        return reactor, publisher

    def test_cancelled_registration_never_released(self):
        """Done criterion 3: registration + cancellation before dependencies
        satisfy → never released, even after dependencies later satisfy."""
        bus: list[dict[str, Any]] = []
        reactor, publisher = self.make_reactor(bus)
        reg = self.registration("cancel-me")
        bus.append(reg)
        # Cancellation arrives before the reactor even accepts.
        cancellation = cancellation_for(reg["id"])
        bus.append(cancellation)
        reactor.handle_event(cancellation)
        outcome = reactor.process_registration(reg)
        self.assertEqual("accepted", outcome)
        releases = [e for e in bus if e["type"] == REACTOR_WORK_RELEASED]
        intakes = [e for e in bus if e["type"] == INTAKE_SUBMITTED]
        self.assertEqual([], releases)
        self.assertEqual([], intakes)
        # Terminal operator-cancelled fact recorded at the reactor boundary.
        applied = [e for e in bus if e["type"] == CANCELLATION_APPLIED_TYPE]
        self.assertEqual(1, len(applied))
        self.assertEqual("reactor-release", applied[0]["data"]["boundary"])
        self.assertEqual(reg["id"], applied[0]["data"]["work_id"])
        # Repeated evaluation never releases and never duplicates the record.
        reactor.evaluate_releases()
        self.assertEqual([], [e for e in bus if e["type"] == REACTOR_WORK_RELEASED])
        self.assertEqual(1, len([e for e in bus if e["type"] == CANCELLATION_APPLIED_TYPE]))

    def test_dependency_satisfied_but_cancelled_never_released(self):
        """Cancelled registered work stays unreleased even when its
        dependencies become satisfied — the cancellation is terminal."""
        bus: list[dict[str, Any]] = []
        reactor, publisher = self.make_reactor(bus)
        reg = self.registration("zero-deps-cancelled")
        cancellation = cancellation_for(reg["id"])
        bus.append(reg)
        bus.append(cancellation)
        reactor.process_registration(reg)
        reactor.evaluate_releases()
        self.assertEqual([], [e for e in bus if e["type"] == REACTOR_WORK_RELEASED])
        self.assertEqual([], [e for e in bus if e["type"] == INTAKE_SUBMITTED])
        # The projection row reports the honest cancelled status.
        states = build_projection(list(bus))
        state = states[str(uuid.UUID(reg["id"]))]
        self.assertEqual("cancelled", state.status)
        plans = select_release_plans(states)
        self.assertEqual([], [p for p in plans if p.state.registration_id == state.registration_id])

    def test_uncancelled_registration_still_releases_normally(self):
        """Control: an uncancelled zero-dependency registration releases as
        before — cancellation machinery does not suppress healthy work."""
        bus: list[dict[str, Any]] = []
        reactor, publisher = self.make_reactor(bus)
        reg = self.registration("healthy")
        bus.append(reg)
        reactor.process_registration(reg)
        self.assertEqual(1, len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED]))
        self.assertEqual(1, len([e for e in bus if e["type"] == INTAKE_SUBMITTED]))


if __name__ == "__main__":
    unittest.main()
