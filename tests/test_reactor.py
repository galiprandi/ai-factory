"""Offline deterministic evidence for the MP-28 Reactor.

These tests never touch a broker. They drive the Reactor projection and
service logic through pure document lists plus in-memory publisher/replay
doubles. Real-broker lifecycle proof belongs to the isolated smoke-topic
harness in ``scripts/events/mp28_reactor_harness.py``.
"""

from __future__ import annotations

import json
import unittest
import uuid
from dataclasses import dataclass
from typing import Any

from ai_factory_events import Contract, construct_event, validate_event
from ai_factory_runtime.concurrency_policy import (
    FIXTURE_POLICY_PATH,
    ConcurrencyPolicyError,
    load_concurrency_policy,
    repository_limit,
)
from ai_factory_runtime.reactor import (
    INTAKE_SUBMITTED,
    REACTOR_REGISTRATION_ACCEPTED,
    REACTOR_REGISTRATION_REJECTED,
    REACTOR_WORK_REGISTERED,
    REACTOR_WORK_RELEASED,
    MERGE_COMPLETED_V2,
    Reactor,
    ReactorConfig,
    build_projection,
    count_active_chains,
    deferred_release_candidates,
    detect_dependency_cycle,
    operator_projection_rows,
    select_release_plans,
)

SOURCE = "urn:ai-factory:producer:test-reactor"
ACTOR = "urn:ai-factory:actor:test.operator"


def fixed_time() -> str:
    return "2026-12-26T00:00:00Z"


def registration(
    title: str,
    dependencies: list[str] | None = None,
    *,
    event_id: str | None = None,
    target_repository: str = "example/repository",
    time_value: str | None = None,
) -> dict[str, Any]:
    return construct_event(
        type=REACTOR_WORK_REGISTERED,
        source=SOURCE,
        actor=ACTOR,
        id=event_id or str(uuid.uuid4()),
        time=time_value or fixed_time(),
        data={
            "title": title,
            "work_text": f"Implement {title}.",
            "target_repository": target_repository,
            "base_branch": "main",
            "dependencies": dependencies or [],
        },
    )


def caused_event(
    event_type: str,
    caused_by: dict[str, Any],
    data: dict[str, Any],
    *,
    event_id: str | None = None,
) -> dict[str, Any]:
    return construct_event(
        type=event_type,
        source=SOURCE,
        actor=ACTOR,
        caused_by=caused_by,
        id=event_id or str(uuid.uuid4()),
        time=fixed_time(),
        data=data,
    )


def acceptance_for(reg: dict[str, Any]) -> dict[str, Any]:
    deps = list(reg["data"].get("dependencies", []))
    return acceptance(reg, deps)


def acceptance(reg: dict[str, Any], dependencies: list[str]) -> dict[str, Any]:
    return caused_event(
        REACTOR_REGISTRATION_ACCEPTED,
        reg,
        {
            "registration_id": reg["id"],
            "dependency_work_ids": dependencies,
            "dependency_semantics": "all_of_terminal_merge",
        },
    )


def merge_chain_documents(reg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Simulate full chain documents: registration → release → intake → pitch → impl → audit → merge."""

    from ai_factory_runtime.reactor import REACTOR_WORK_RELEASED, INTAKE_SUBMITTED as INTAKE

    release = caused_event(
        REACTOR_WORK_RELEASED,
        reg,
        {
            "registration_id": reg["id"],
            "dependency_work_ids": [],
            "dependency_semantics": "all_of_terminal_merge",
            "satisfying_trigger_event_ids": [],
        },
    )
    intake = caused_event(
        INTAKE,
        release,
        {
            "title": reg["data"]["title"],
            "work_text": reg["data"]["work_text"],
            "target_repository": "example/repository",
            "base_branch": "main",
        },
    )
    pitch = caused_event(
        "ai_factory.pitch.approved.v1",
        intake,
        {"title": reg["data"]["title"], "pitch_text": "pitch"},
    )
    impl = caused_event(
        "ai_factory.implementation.completed.v2",
        pitch,
        {"outcome": "completed", "summary": "done", "repository": "example/repository"},
    )
    audit = caused_event(
        "ai_factory.audit.completed.v2",
        impl,
        {"verdict": "pass", "findings": "ok"},
    )
    merge = caused_event(
        MERGE_COMPLETED_V2,
        audit,
        {"repository": "example/repository", "summary": "merged"},
    )
    return [release, intake, pitch, impl, audit, merge], merge


def merge_for_registration_chain(reg: dict[str, Any]) -> dict[str, Any]:
    return merge_chain_documents(reg)[1]


def direct_chain_documents(reg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Full chain rooted directly in the registration."""
    pitch = caused_event(
        "ai_factory.pitch.approved.v1",
        reg,
        {"title": reg["data"]["title"], "pitch_text": "pitch"},
    )
    impl = caused_event(
        "ai_factory.implementation.completed.v2",
        pitch,
        {"outcome": "completed", "summary": "done", "repository": "example/repository"},
    )
    audit = caused_event(
        "ai_factory.audit.completed.v2",
        impl,
        {"verdict": "pass", "findings": "ok"},
    )
    merge = caused_event(
        MERGE_COMPLETED_V2,
        audit,
        {"repository": "example/repository", "summary": "merged"},
    )
    return [pitch, impl, audit, merge], merge


def direct_chain_merge(reg: dict[str, Any]) -> dict[str, Any]:
    """Simulate a chain rooted directly in the registration (non-Reactor path).

    In this chain the registration itself is the root; pitch.approved is caused
    directly by the registration. The merge correlation root is therefore the
    registration ID itself.
    """

    pitch = caused_event(
        "ai_factory.pitch.approved.v1",
        reg,
        {"title": reg["data"]["title"], "pitch_text": "pitch"},
    )
    impl = caused_event(
        "ai_factory.implementation.completed.v2",
        pitch,
        {"outcome": "completed", "summary": "done", "repository": "example/repository"},
    )
    audit = caused_event(
        "ai_factory.audit.completed.v2",
        impl,
        {"verdict": "pass", "findings": "ok"},
    )
    return caused_event(
        MERGE_COMPLETED_V2,
        audit,
        {"repository": "example/repository", "summary": "merged"},
    )


class FakeDelivery:
    def __init__(self, offset: int):
        self.topic = "test"
        self.partition = 0
        self.offset = offset


class FakePublisher:
    """In-memory publisher double recording every published event."""

    def __init__(self, bus: list[dict[str, Any]]):
        self.bus = bus
        self.published: list[dict[str, Any]] = []
        self.contract = Contract.load()

    def publish(self, event: dict[str, Any]) -> FakeDelivery:
        issues = validate_event(event, contract=self.contract)
        if issues:
            raise AssertionError(f"fake publisher received invalid event: {[i.code for i in issues]}")
        self.published.append(event)
        self.bus.append(event)
        return FakeDelivery(len(self.bus))

    def close(self) -> None:
        pass


def make_reactor(
    bus: list[dict[str, Any]],
    policy: dict[str, int] | None = None,
) -> tuple[Reactor, FakePublisher]:
    def scanner() -> list[dict[str, Any]]:
        return list(bus)

    publisher = FakePublisher(bus)
    reactor = Reactor(
        ReactorConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("fake:9092",),
            concurrency_policy=policy,
        ),
        publisher=publisher,
        replay_scanner=scanner,
    )
    return reactor, publisher


class ContractValidationOfNewTypesTest(unittest.TestCase):
    def test_valid_registration_passes_contract(self):
        reg = registration("alpha")
        issues = validate_event(reg, contract=Contract.load())
        self.assertEqual([], [i.code for i in issues])

    def test_missing_dependencies_field_invalid(self):
        reg = registration("alpha")
        del reg["data"]["dependencies"]
        issues = validate_event(json.dumps(reg), contract=Contract.load())
        self.assertIn("payload-schema-violation", [i.code for i in issues])

    def test_unknown_payload_field_invalid(self):
        reg = registration("alpha")
        reg["data"]["extra"] = "x"
        issues = validate_event(json.dumps(reg), contract=Contract.load())
        self.assertIn("payload-unknown-field", [i.code for i in issues])

    def test_non_uuid_dependency_invalid(self):
        reg = registration("alpha", dependencies=["not-a-uuid"])
        issues = validate_event(json.dumps(reg), contract=Contract.load())
        self.assertIn("payload-schema-violation", [i.code for i in issues])


class ProjectionTest(unittest.TestCase):
    def test_zero_dependency_registration_is_immediately_releasable(self):
        reg = registration("zero-deps")
        states = build_projection([reg, acceptance_for(reg)])
        state = states[str(uuid.UUID(reg["id"]))]
        self.assertTrue(state.evaluation.accepted)
        plans = select_release_plans(states)
        self.assertEqual(1, len(plans))
        self.assertEqual((), plans[0].satisfying_trigger_event_ids)

    def test_single_dependency_holds_until_merge(self):
        reg_a = registration("A")
        reg_b = registration("B", dependencies=[reg_a["id"]])
        states = build_projection([reg_a, reg_b])
        key_b = str(uuid.UUID(reg_b["id"]))
        state_b = states[key_b]
        self.assertTrue(state_b.evaluation.accepted)
        # A not merged → B not released. A itself has zero deps so it is a
        # legitimate independent release candidate; filter B explicitly.
        plans_b = [p for p in select_release_plans(states) if p.state.registration_id == key_b]
        self.assertEqual([], plans_b)

    def test_born_satisfied_when_merge_precedes_registration(self):
        reg_a = registration("A")
        chain_a, merge_a = direct_chain_documents(reg_a)
        reg_b = registration("B", dependencies=[reg_a["id"]])
        states = build_projection([reg_a, acceptance_for(reg_a), *chain_a, reg_b, acceptance_for(reg_b)])
        key_b = str(uuid.UUID(reg_b["id"]))
        state_b = states[key_b]
        self.assertIn(str(uuid.UUID(reg_a["id"])), state_b.satisfied_triggers)
        # Dependency-semantics focus: explicit parallel policy so the MP-38+
        # per-repository active-chain concurrency limit (default 1) does not
        # defer one of the two same-repository candidates.
        parallel_policy = {"example/repository": 10}
        plans_b = [
            p for p in select_release_plans(states, parallel_policy) if p.state.registration_id == key_b
        ]
        self.assertEqual(1, len(plans_b))
        self.assertIn(merge_a["id"], plans_b[0].satisfying_trigger_event_ids)

    def test_conjunctive_dependencies_all_required(self):
        reg_a = registration("A")
        reg_b = registration("B")
        reg_c = registration("C", dependencies=[reg_a["id"], reg_b["id"]])
        chain_a, merge_a = direct_chain_documents(reg_a)
        # Only A merged: C must not release.
        states = build_projection([reg_a, acceptance_for(reg_a), reg_b, acceptance_for(reg_b), reg_c, acceptance_for(reg_c), *chain_a])
        key_c = str(uuid.UUID(reg_c["id"]))
        plans_c = [p for p in select_release_plans(states) if p.state.registration_id == key_c]
        self.assertEqual([], plans_c)
        chain_b, merge_b = direct_chain_documents(reg_b)
        states = build_projection([reg_a, acceptance_for(reg_a), reg_b, acceptance_for(reg_b), reg_c, acceptance_for(reg_c), *chain_a, *chain_b])
        state_c = states[key_c]
        self.assertEqual(
            frozenset({str(uuid.UUID(reg_a["id"])), str(uuid.UUID(reg_b["id"]))}),
            state_c.satisfied_triggers,
        )
        # Dependency-semantics focus: explicit parallel policy so the active-
        # chain concurrency limit does not defer same-repository candidates.
        parallel_policy = {"example/repository": 10}
        plans_c = [
            p for p in select_release_plans(states, parallel_policy) if p.state.registration_id == key_c
        ]
        self.assertEqual(1, len(plans_c))
        self.assertEqual(2, len(plans_c[0].satisfying_trigger_event_ids))

    def test_unknown_dependency_rejected(self):
        reg = registration("X", dependencies=[str(uuid.uuid4())])
        states = build_projection([reg])
        state = states[str(uuid.UUID(reg["id"]))]
        self.assertFalse(state.evaluation.accepted)
        self.assertEqual("unknown-dependency", state.evaluation.rejection_reason)

    def test_self_dependency_rejected(self):
        reg_id = str(uuid.uuid4())
        reg = registration("X", dependencies=[reg_id], event_id=reg_id)
        states = build_projection([reg])
        state = states[str(uuid.UUID(reg_id))]
        self.assertFalse(state.evaluation.accepted)
        self.assertEqual("self-dependency", state.evaluation.rejection_reason)

    def test_cycle_rejected_loudly(self):
        id_a = str(uuid.uuid4())
        id_b = str(uuid.uuid4())
        reg_a = registration("A", event_id=id_a)
        # B depends on A — valid at this point.
        reg_b = registration("B", dependencies=[id_a], event_id=id_b)
        # A2 (re-registration of A as a NEW registration) depends on B.
        # There is no cycle yet because reg_a has no dependencies.
        # Now introduce a true cycle attempt: C depends on D, D depends on C.
        # D's dependency on C is unknown at D's registration time → rejected.
        # True cycles require both to exist; construct: E accepts (deps=[id_a]),
        # then F depends on E and... For a deterministic cycle test, build edges manually.
        edges = {
            str(uuid.UUID(id_a)): (str(uuid.UUID(id_b)),),
            str(uuid.UUID(id_b)): (str(uuid.UUID(id_a)),),
        }
        cycle = detect_dependency_cycle(str(uuid.UUID(id_a)), (str(uuid.UUID(id_b)),), edges)
        self.assertNotEqual((), cycle)

    def test_cycle_detection_rejects_when_edges_would_close_loop(self):
        """Defensive cycle validation: even though strict prior-visibility makes
        pure registration cycles structurally unreachable in v1, the validator
        must reject loudly if bus-order edges ever close a loop (future batch
        semantics or hand-constructed orderings)."""
        id_x = str(uuid.uuid4())
        id_y = str(uuid.uuid4())
        # Hand-construct a bus ordering where both registrations exist and edges
        # would form a loop: x->y and y->x. The first in bus order is rejected
        # as unknown (prior visibility), which itself prevents the loop; the
        # detection function must additionally identify loops in edge sets.
        reg_x = registration("x", dependencies=[id_y], event_id=id_x)
        reg_y = registration("y", dependencies=[id_x], event_id=id_y)
        states = build_projection([reg_x, reg_y])
        # x is first: its dependency y is unknown in prior bus order → loud rejection.
        self.assertEqual("unknown-dependency", states[str(uuid.UUID(id_x))].evaluation.rejection_reason)
        # The defensive detector still identifies the loop in the hand-built edge set.
        edges = {str(uuid.UUID(id_x)): (str(uuid.UUID(id_y)),), str(uuid.UUID(id_y)): (str(uuid.UUID(id_x)),)}
        self.assertNotEqual((), detect_dependency_cycle(str(uuid.UUID(id_x)), (str(uuid.UUID(id_y)),), edges))

    def test_forward_reference_rejected_as_unknown(self):
        id_x = str(uuid.uuid4())
        reg_early = registration("early", dependencies=[id_x])
        reg_late = registration("late", event_id=id_x)
        states = build_projection([reg_early, reg_late])
        state_early = states[str(uuid.UUID(reg_early["id"]))]
        self.assertFalse(state_early.evaluation.accepted)
        self.assertEqual("unknown-dependency", state_early.evaluation.rejection_reason)

    def test_merge_of_unrelated_work_does_not_satisfy(self):
        reg_a = registration("A")
        reg_other = registration("other")
        chain_other, merge_other = direct_chain_documents(reg_other)
        reg_b = registration("B", dependencies=[reg_a["id"]])
        states = build_projection([reg_a, reg_other, *chain_other, reg_b])
        key_b = str(uuid.UUID(reg_b["id"]))
        self.assertNotIn(str(uuid.UUID(reg_a["id"])), states[key_b].satisfied_triggers)


class ServiceBehaviorTest(unittest.TestCase):
    def test_zero_dependency_registration_publishes_acceptance_release_intake(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg = registration("zero-deps")
        bus.append(reg)
        outcome = reactor.process_registration(reg)
        self.assertEqual("accepted", outcome)
        types = [e["type"] for e in publisher.published]
        self.assertIn(REACTOR_REGISTRATION_ACCEPTED, types)
        self.assertIn(REACTOR_WORK_RELEASED, types)
        self.assertIn(INTAKE_SUBMITTED, types)
        release = next(e for e in publisher.published if e["type"] == REACTOR_WORK_RELEASED)
        intake = next(e for e in publisher.published if e["type"] == INTAKE_SUBMITTED)
        # Intake caused by release; correlation rooted in registration.
        self.assertEqual(release["id"], intake["causationid"])
        self.assertEqual(reg["id"], intake["correlationid"])
        self.assertEqual(reg["id"], release["causationid"])
        # Payload copied exactly.
        self.assertEqual(reg["data"]["title"], intake["data"]["title"])
        self.assertEqual(reg["data"]["work_text"], intake["data"]["work_text"])
        self.assertNotIn("dependencies", intake["data"])

    def test_dependent_work_held_until_merge_then_released_once(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg_a = registration("A")
        bus.append(reg_a)
        reactor.process_registration(reg_a)
        intake_count = len([e for e in publisher.published if e["type"] == INTAKE_SUBMITTED])
        self.assertEqual(1, intake_count)  # A itself released (zero deps)

        reg_b = registration("B", dependencies=[reg_a["id"]])
        bus.append(reg_b)
        reactor.process_registration(reg_b)
        intakes_for_b = [
            e for e in publisher.published
            if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "B"
        ]
        # B depends on A which is NOT merged (only released) → held.
        self.assertEqual([], intakes_for_b)

        # Now simulate A's merge.
        chain_a, merge_a = merge_chain_documents(reg_a)
        bus.extend(chain_a)
        reactor.handle_event(merge_a)
        intakes_for_b = [
            e for e in publisher.published
            if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "B"
        ]
        self.assertEqual(1, len(intakes_for_b))
        # Release fact carries satisfying trigger event id = merge event.
        release_b = next(
            e for e in publisher.published
            if e["type"] == REACTOR_WORK_RELEASED and e["data"]["registration_id"] == reg_b["id"]
        )
        self.assertIn(merge_a["id"], release_b["data"]["satisfying_trigger_event_ids"])
        self.assertEqual(reg_b["id"], intakes_for_b[0]["correlationid"])

    def test_invalid_registration_visibly_rejected_not_held(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg = registration("X", dependencies=[str(uuid.uuid4())])
        bus.append(reg)
        outcome = reactor.process_registration(reg)
        self.assertEqual("rejected", outcome)
        rejection = next(e for e in publisher.published if e["type"] == REACTOR_REGISTRATION_REJECTED)
        self.assertEqual("unknown-dependency", rejection["data"]["rejection_reason"])
        self.assertEqual([], [e for e in publisher.published if e["type"] == INTAKE_SUBMITTED])

    def test_restart_replay_does_not_duplicate_release_or_intake(self):
        bus: list[dict[str, Any]] = []
        reactor1, publisher1 = make_reactor(bus)
        reg = registration("restart-test")
        bus.append(reg)
        reactor1.process_registration(reg)
        count_intakes = len([e for e in bus if e["type"] == INTAKE_SUBMITTED])
        count_releases = len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED])
        self.assertEqual(1, count_intakes)
        self.assertEqual(1, count_releases)

        # Simulate restart: brand new Reactor instance, no memory beyond bus.
        reactor2, publisher2 = make_reactor(bus)
        outcome = reactor2.process_registration(reg)
        # Registration already accepted/released in bus facts.
        self.assertNotEqual("rejected", outcome)
        reactor2.evaluate_releases()
        count_intakes_after = len([e for e in bus if e["type"] == INTAKE_SUBMITTED])
        count_releases_after = len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED])
        self.assertEqual(1, count_intakes_after)
        self.assertEqual(1, count_releases_after)

    def test_correlation_rooted_in_registration_not_dependency(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg_a = registration("A")
        bus.append(reg_a)
        reactor.process_registration(reg_a)
        chain_a, merge_a = merge_chain_documents(reg_a)
        bus.extend(chain_a)
        reg_b = registration("B", dependencies=[reg_a["id"]])
        bus.append(reg_b)
        reactor.process_registration(reg_b)
        intake_b = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "B"
        )
        self.assertEqual(reg_b["id"], intake_b["correlationid"])
        self.assertNotEqual(reg_a["id"], intake_b["correlationid"])
        self.assertNotEqual(merge_a["correlationid"], intake_b["correlationid"])

    def test_ambiguous_intake_publication_window_reconciled(self):
        """Release visible but intake missing → reconcile republishes exactly one intake."""
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg = registration("ambiguous")
        bus.append(reg)
        reactor.process_registration(reg)
        intakes = [e for e in bus if e["type"] == INTAKE_SUBMITTED]
        self.assertEqual(1, len(intakes))
        # Simulate the crash window: remove the intake from the bus as if its
        # publication acknowledgment was lost and the write never landed.
        bus.remove(intakes[0])
        reactor2, publisher2 = make_reactor(bus)
        reactor2.evaluate_releases()
        intakes_after = [e for e in bus if e["type"] == INTAKE_SUBMITTED]
        releases_after = [e for e in bus if e["type"] == REACTOR_WORK_RELEASED]
        self.assertEqual(1, len(intakes_after))
        self.assertEqual(1, len(releases_after))
        # Running reconciliation again must not duplicate.
        reactor2.evaluate_releases()
        self.assertEqual(1, len([e for e in bus if e["type"] == INTAKE_SUBMITTED]))
        self.assertEqual(1, len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED]))

    def test_visibility_rows_expose_held_released_rejected(self):
        reg_a = registration("A")
        reg_bad = registration("bad", dependencies=[str(uuid.uuid4())])
        rows = operator_projection_rows([reg_a, reg_bad])
        statuses = {row["title"]: row["status"] for row in rows}
        # bad is rejected by projection even before reactor publishes fact.
        self.assertEqual("rejected", statuses["bad"])
        # A is accepted candidate — status held (no acceptance fact in bus yet).
        self.assertIn(statuses["A"], {"held", "seen"})


def continue_chain_documents(intake: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Continue a released chain from the reactor-published intake fact.

    Unlike ``merge_chain_documents`` (which simulates release+intake for
    dependency parents the reactor never released in-test), this helper starts
    at the genuine bus-visible intake so no duplicate release or intake facts
    enter the bus.
    """

    pitch = caused_event(
        "ai_factory.pitch.approved.v1",
        intake,
        {"title": intake["data"]["title"], "pitch_text": "pitch"},
    )
    impl = caused_event(
        "ai_factory.implementation.completed.v2",
        pitch,
        {"outcome": "completed", "summary": "done", "repository": intake["data"]["target_repository"]},
    )
    audit = caused_event(
        "ai_factory.audit.completed.v2",
        impl,
        {"verdict": "pass", "findings": "ok"},
    )
    merge = caused_event(
        MERGE_COMPLETED_V2,
        audit,
        {"repository": intake["data"]["target_repository"], "summary": "merged"},
    )
    return [pitch, impl, audit, merge], merge


def not_buildable_verdict_for(intake: dict[str, Any]) -> dict[str, Any]:
    return caused_event(
        "ai_factory.intake.verdict_recorded.v1",
        intake,
        {
            "verdict": "not-buildable",
            "summary": "not buildable",
            "feedback": [{"kind": "ambiguity", "message": "unclear", "action": "sharpen"}],
            "mechanical_checks": {
                "input_characters": 10,
                "explicit_references": [],
                "hard_failures": [],
            },
            "submission_title": intake["data"]["title"],
            "target_repository": intake["data"]["target_repository"],
            "base_branch": intake["data"]["base_branch"],
            "base_commit": "deadbeef",
        },
    )


def operator_cancellation_for(work_id: str) -> dict[str, Any]:
    return construct_event(
        type="ai_factory.work_cancellation.requested.v1",
        source=SOURCE,
        actor="urn:ai-factory:actor:operator.test",
        id=str(uuid.uuid4()),
        time=fixed_time(),
        caused_by=None,
        data={"work_id": work_id},
    )


class ConcurrencyPolicyLoadingTest(unittest.TestCase):
    def test_absent_configuration_is_empty_all_defaults_policy(self):
        self.assertEqual({}, load_concurrency_policy(None))
        self.assertEqual(1, repository_limit({}, "any/repository"))

    def test_fixture_policy_loads_and_overrides_default(self):
        policy = load_concurrency_policy(FIXTURE_POLICY_PATH)
        self.assertEqual(3, repository_limit(policy, "fixture/parallel-repository"))
        self.assertEqual(1, repository_limit(policy, "fixture/serial-repository"))
        self.assertEqual(1, repository_limit(policy, "unconfigured/repository"))

    def test_malformed_policy_fails_closed(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text('{"repository_limits": {"a/b": 0}}', encoding="utf-8")
            with self.assertRaises(ConcurrencyPolicyError):
                load_concurrency_policy(bad)
            missing = Path(tmp) / "missing.json"
            with self.assertRaises(ConcurrencyPolicyError):
                load_concurrency_policy(missing)
            nonint = Path(tmp) / "nonint.json"
            nonint.write_text('{"repository_limits": {"a/b": "two"}}', encoding="utf-8")
            with self.assertRaises(ConcurrencyPolicyError):
                load_concurrency_policy(nonint)


class ActiveChainConcurrencyTest(unittest.TestCase):
    """MP active-chain concurrency limit evidence, offline and deterministic."""

    def test_default_limit_one_defers_second_same_repository_chain(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)  # no policy: default 1 everywhere
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        intakes = [e for e in bus if e["type"] == INTAKE_SUBMITTED]
        titles = sorted(e["data"]["title"] for e in intakes)
        # Exactly one chain released; the other is deferred, not rejected.
        self.assertEqual(["first"], titles)
        self.assertEqual(
            [], [e for e in bus if e["type"] == REACTOR_REGISTRATION_REJECTED],
        )
        acceptances = [e for e in bus if e["type"] == REACTOR_REGISTRATION_ACCEPTED]
        # Both registrations are accepted — deferral is upstream of nothing.
        self.assertEqual(2, len(acceptances))
        # The deferral is visible in service logs as a non-terminal condition.
        states = build_projection(bus)
        rows = deferred_release_candidates(states, {})
        self.assertEqual(1, len(rows))
        self.assertEqual(str(uuid.UUID(reg_b["id"])), rows[0]["registration_id"])
        self.assertEqual(1, rows[0]["concurrency_limit"])
        self.assertEqual(1, rows[0]["active_chains"])

    def test_explicit_limit_greater_than_one_allows_parallel_chains(self):
        bus: list[dict[str, Any]] = []
        policy = {"example/repository": 2}
        reactor, publisher = make_reactor(bus, policy)
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        intakes = sorted(
            (e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED),
        )
        self.assertEqual(["first", "second"], intakes)
        # But a third chain still exceeds the limit and defers.
        reg_c = registration("third")
        bus.append(reg_c)
        reactor.process_registration(reg_c)
        intakes_after = sorted(
            (e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED),
        )
        self.assertEqual(["first", "second"], intakes_after)

    def test_different_repositories_do_not_share_slots(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        reg_a = registration("first", target_repository="one/repo")
        reg_b = registration("second", target_repository="two/repo")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        intakes = sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED)
        self.assertEqual(["first", "second"], intakes)

    def test_terminal_merge_frees_the_slot_and_deferred_chain_releases(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        self.assertEqual(
            ["first"],
            sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED),
        )
        # First chain merges (terminal) — slot frees; evaluation reconsiders.
        intake_a = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "first"
        )
        chain_a, merge_a = continue_chain_documents(intake_a)
        bus.extend(chain_a)
        reactor.handle_event(merge_a)
        intakes = sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED)
        self.assertEqual(["first", "second"], intakes)
        # No duplication: exactly one release and one intake per registration.
        self.assertEqual(
            2, len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED]),
        )
        # Terminal evidence is visible in operator rows.
        rows = operator_projection_rows(bus, {})
        row_a = next(row for row in rows if row["title"] == "first")
        self.assertEqual("terminal", row_a["status"])
        self.assertTrue(row_a["chain_terminal"])
        self.assertIn("merge.completed", row_a["chain_terminal_evidence"])

    def test_gatekeeper_not_buildable_verdict_frees_the_slot(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        intake_a = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "first"
        )
        verdict = not_buildable_verdict_for(intake_a)
        bus.append(verdict)
        reactor.handle_event(verdict)
        intakes = sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED)
        self.assertEqual(["first", "second"], intakes)

    def test_operator_cancellation_frees_the_slot(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        intake_a = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "first"
        )
        cancellation = operator_cancellation_for(intake_a["id"])
        bus.append(cancellation)
        reactor.handle_event(cancellation)
        intakes = sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED)
        self.assertEqual(["first", "second"], intakes)

    def test_first_come_first_served_ordering_by_original_intake_fact_time(self):
        bus: list[dict[str, Any]] = []
        policy = {"example/repository": 2}
        reactor, _publisher = make_reactor(bus, policy)
        # Fill both slots.
        reg_x = registration("blocker-one", time_value="2026-12-26T00:00:01Z")
        reg_y = registration("blocker-two", time_value="2026-12-26T00:00:02Z")
        bus.extend([reg_x, reg_y])
        reactor.process_registration(reg_x)
        reactor.process_registration(reg_y)
        # Three deferred candidates registered out of order in processing but
        # with distinct original intake fact times.
        reg_late = registration("late", time_value="2026-12-26T00:00:05Z")
        reg_early = registration("early", time_value="2026-12-26T00:00:03Z")
        reg_mid = registration("mid", time_value="2026-12-26T00:00:04Z")
        bus.extend([reg_late, reg_early, reg_mid])
        for reg in (reg_late, reg_early, reg_mid):
            reactor.process_registration(reg)
        states = build_projection(bus)
        rows = deferred_release_candidates(states, policy)
        titles_by_position = {
            row["deferred_position"]: row["registration_id"] for row in rows
        }
        # Positions follow original intake fact time, not processing order.
        self.assertEqual(str(uuid.UUID(reg_early["id"])), titles_by_position[1])
        self.assertEqual(str(uuid.UUID(reg_mid["id"])), titles_by_position[2])
        self.assertEqual(str(uuid.UUID(reg_late["id"])), titles_by_position[3])
        # Free exactly one slot: the earliest deferred chain must win it.
        intake_x = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "blocker-one"
        )
        chain_x, merge_x = continue_chain_documents(intake_x)
        bus.extend(chain_x)
        reactor.handle_event(merge_x)
        intakes = sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED)
        self.assertIn("early", intakes)
        self.assertNotIn("mid", intakes)
        self.assertNotIn("late", intakes)

    def test_deferral_state_observable_in_operator_rows(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        rows = operator_projection_rows(bus, {})
        row_b = next(row for row in rows if row["title"] == "second")
        # Deferral is explicit, non-terminal, and machine-queryable.
        self.assertTrue(row_b["deferred"])
        self.assertEqual("active-chain-concurrency-limit", row_b["deferred_reason"])
        self.assertEqual(1, row_b["concurrency_limit"])
        self.assertEqual(1, row_b["active_chains"])
        self.assertIsNotNone(row_b["deferred_position"])
        # Deferred rows are not terminal vocabulary: status stays non-terminal.
        self.assertNotEqual("terminal", row_b["status"])
        row_a = next(row for row in rows if row["title"] == "first")
        self.assertFalse(row_a["deferred"])
        # Once the first chain terminates, deferral clears from the projection.
        intake_a = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "first"
        )
        chain_a, merge_a = continue_chain_documents(intake_a)
        bus.extend(chain_a)
        reactor.handle_event(merge_a)
        rows_after = operator_projection_rows(bus, {})
        row_b_after = next(row for row in rows_after if row["title"] == "second")
        self.assertFalse(row_b_after["deferred"])
        self.assertEqual("released", row_b_after["status"])

    def test_deferral_does_not_reorder_or_duplicate_across_reconciliations(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        reg_a = registration("first")
        reg_b = registration("second")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        # Repeated evaluation while the slot is occupied must not duplicate
        # or reorder anything: no facts at all are published for the deferral.
        reactor.evaluate_releases()
        reactor.evaluate_releases()
        self.assertEqual(
            1, len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED]),
        )
        # A fresh reactor (restart) derives the same deferral from the bus.
        reactor2, _publisher2 = make_reactor(bus)
        reactor2.evaluate_releases()
        self.assertEqual(
            1, len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED]),
        )
        states = build_projection(bus)
        rows = deferred_release_candidates(states, {})
        self.assertEqual(1, len(rows))


class IntakeBypassDetectionTest(unittest.TestCase):
    """MP-intake-enforcement: a direct intake submission is a loud incident.

    The single enforced intake path is registration -> release -> intake. An
    intake.submitted fact whose causation chain contains no reactor release
    proves a bypassing entry point; the reactor must surface it through the
    existing human-intervention fact machinery instead of absorbing it
    silently.
    """

    def _direct_intake(self) -> dict[str, Any]:
        return construct_event(
            type=INTAKE_SUBMITTED,
            source="urn:ai-factory:producer:bypassing-tool",
            actor=ACTOR,
            data={
                "title": "bypassed work",
                "work_text": "do things",
                "target_repository": "example/repository",
                "base_branch": "main",
            },
        )

    def test_direct_intake_publication_produces_loud_intervention_fact(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        intake = self._direct_intake()
        bus.append(intake)
        reactor.handle_event(intake)
        interventions = [
            e for e in bus if e["type"] == "ai_factory.human_intervention.requested.v1"
        ]
        self.assertEqual(1, len(interventions))
        intervention = interventions[0]
        # The escalation is causally anchored in the bypassing intake fact.
        self.assertEqual(intake["id"], intervention["causationid"])
        self.assertIn("bypass", intervention["data"]["summary"])
        self.assertIn(intake["id"], intervention["data"]["context"])
        # The contract-valid fact passes strict validation.
        self.assertEqual([], validate_event(intervention, contract=Contract.load()))

    def test_bypass_escalation_is_idempotent_per_intake_within_one_process(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        intake = self._direct_intake()
        bus.append(intake)
        reactor.handle_event(intake)
        reactor.handle_event(intake)
        interventions = [
            e for e in bus if e["type"] == "ai_factory.human_intervention.requested.v1"
        ]
        self.assertEqual(1, len(interventions))

    def test_reactor_released_intake_is_never_escalated(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        reg = registration("legitimate")
        bus.append(reg)
        reactor.process_registration(reg)
        intakes = [e for e in bus if e["type"] == INTAKE_SUBMITTED]
        self.assertEqual(1, len(intakes))
        # The reactor consumes its own release-caused intake from the bus.
        reactor.handle_event(intakes[0])
        interventions = [
            e for e in bus if e["type"] == "ai_factory.human_intervention.requested.v1"
        ]
        self.assertEqual([], interventions)


class ReactorLivenessTest(unittest.TestCase):
    """Silent-death hardening: the reactor heartbeat makes its own death observable."""

    def test_heartbeat_publication_is_contract_valid(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)
        self.assertTrue(reactor.maybe_emit_heartbeat(force=True))
        heartbeats = [e for e in bus if e["type"] == "ai_factory.liveness.heartbeat.v1"]
        self.assertEqual(1, len(heartbeats))
        heartbeat = heartbeats[0]
        self.assertEqual([], validate_event(heartbeat, contract=Contract.load()))
        self.assertEqual("reactor", heartbeat["data"]["component"])
        self.assertEqual("liveness/reactor", heartbeat["subject"])

    def test_heartbeat_cadence_suppresses_premature_emission(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        self.assertTrue(reactor.maybe_emit_heartbeat(force=True))
        # Immediate second emission within the cadence window is suppressed.
        self.assertFalse(reactor.maybe_emit_heartbeat())
        heartbeats = [e for e in bus if e["type"] == "ai_factory.liveness.heartbeat.v1"]
        self.assertEqual(1, len(heartbeats))

    def test_heartbeat_publication_failure_never_raises(self):
        bus: list[dict[str, Any]] = []
        reactor, publisher = make_reactor(bus)

        class BrokenPublisher:
            def publish(self, event):  # noqa: ANN001 - test double
                raise RuntimeError("broker dead")

        reactor._publisher = BrokenPublisher()
        # Must not raise; best-effort by design.
        self.assertFalse(reactor.maybe_emit_heartbeat(force=True))


class BatchSerializationRegressionTest(unittest.TestCase):
    """Regression proof for the 2027-01-01 six-chain same-repository batch.

    Reference scenario: six zero-dependency chains against one target
    repository submitted as a batch. Post-fix, chain two must not release
    while chain one is non-terminal — the batch serializes in
    first-come-first-served order, exactly the failure class the enforcement
    machinery exists to prevent.
    """

    def test_six_chain_batch_serializes_one_at_a_time(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)  # default limit 1 everywhere
        registrations = [
            registration(
                f"chain-{index}",
                target_repository="galiprandi/sudoku",
                time_value=f"2027-01-01T21:2{index}:00Z",
            )
            for index in range(6)
        ]
        for reg in registrations:
            bus.append(reg)
        for reg in registrations:
            reactor.process_registration(reg)

        # Exactly one chain released after the full batch is registered.
        intakes = [e for e in bus if e["type"] == INTAKE_SUBMITTED]
        self.assertEqual(1, len(intakes))
        self.assertEqual("chain-0", intakes[0]["data"]["title"])
        # All six registrations are accepted — deferral is not rejection.
        acceptances = [e for e in bus if e["type"] == REACTOR_REGISTRATION_ACCEPTED]
        self.assertEqual(6, len(acceptances))
        self.assertEqual([], [e for e in bus if e["type"] == REACTOR_REGISTRATION_REJECTED])

        # The batch then serializes strictly in intake-fact order: each chain
        # releases only after its predecessor reaches terminal merge.
        for index in range(6):
            released_titles = sorted(
                e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED
            )
            self.assertEqual([f"chain-{index}"], released_titles[-1:])
            self.assertEqual(index + 1, len(released_titles))
            intake = next(
                e for e in bus
                if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == f"chain-{index}"
            )
            chain_documents, merge = continue_chain_documents(intake)
            bus.extend(chain_documents)
            reactor.handle_event(merge)

        # All six chains eventually released exactly once — no loss, no
        # duplication, no reordering.
        final_titles = sorted(
            e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED
        )
        self.assertEqual([f"chain-{i}" for i in range(6)], final_titles)
        self.assertEqual(6, len([e for e in bus if e["type"] == REACTOR_WORK_RELEASED]))

    def test_second_chain_does_not_release_while_first_is_non_terminal(self):
        bus: list[dict[str, Any]] = []
        reactor, _publisher = make_reactor(bus)
        reg_a = registration("chain-one", target_repository="galiprandi/sudoku")
        reg_b = registration("chain-two", target_repository="galiprandi/sudoku")
        bus.extend([reg_a, reg_b])
        reactor.process_registration(reg_a)
        reactor.process_registration(reg_b)
        # Chain one is in flight but nowhere near terminal: a mid-chain
        # implementation fact does not free the slot.
        intake_a = next(
            e for e in bus if e["type"] == INTAKE_SUBMITTED and e["data"]["title"] == "chain-one"
        )
        pitch = caused_event(
            "ai_factory.pitch.approved.v1",
            intake_a,
            {"title": "chain-one", "pitch_text": "pitch"},
        )
        impl = caused_event(
            "ai_factory.implementation.completed.v2",
            pitch,
            {"outcome": "completed", "summary": "done", "repository": "galiprandi/sudoku"},
        )
        bus.extend([pitch, impl])
        reactor.handle_event(impl)
        titles = sorted(e["data"]["title"] for e in bus if e["type"] == INTAKE_SUBMITTED)
        self.assertEqual(["chain-one"], titles)


if __name__ == "__main__":
    unittest.main()
