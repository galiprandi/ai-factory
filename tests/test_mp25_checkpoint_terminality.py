"""MP-25 round-3 correction tests: checkpoint recovery × verdict terminality.

MP-21 post-session checkpoint recovery exists to avoid re-running completed
agent work. MP-25 round 2 added verdict terminality: a human resolution
supersedes the uncertain verdict generation that preceded it. These tests close
the interaction matrix between those mechanisms. The central invariant is that
checkpoint recovery may reuse only work from the current verdict generation;
it must never resurrect a superseded judgment as the human-approved redispatch.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events import construct_event
from ai_factory_runtime import JobResult
import ai_factory_runtime.dispatcher as dispatcher_module
from ai_factory_runtime.dispatcher import (
    INTERVENTION_REQUESTED,
    PITCH_APPROVED,
    DispatcherError,
)
from ai_factory_runtime.gatekeeper import GatekeeperContext, VERDICT_FILENAME

from tests.test_dispatcher_gatekeeper import submission_event, verdict_event
from tests.test_mp25_ambiguous_publication import FakeMediator, InMemoryBus, make_correction_dispatcher
from tests.test_mp25_redispatch_reconciliation import (
    CleanBusPublisher,
    artifact_for,
    bus_events_of,
    resolution_for,
)

VERDICT_TYPE = "ai_factory.intake.verdict_recorded.v1"


class SimulatedProcessDeath(RuntimeError):
    """Fault-injection control-flow exception standing in for violent process death."""


class CheckpointingSemanticRuntime:
    """Runtime boundary writing MP-21-shaped durable checkpoints plus verdict artifacts."""

    def __init__(self, tmp: str, artifacts: list[dict]):
        self.tmp = Path(tmp)
        self.artifacts = list(artifacts)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        self.calls.append({"attempt": attempt, "job_id": job_id, "workdir": str(delivery.workdir)})
        artifact = self.artifacts[min(len(self.calls), len(self.artifacts)) - 1]
        (delivery.workdir / VERDICT_FILENAME).write_text(json.dumps(artifact), encoding="utf-8")
        assert job_id is not None
        log_dir = self.tmp / "job-logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        details = {
            "schema_version": 1,
            "job_id": job_id,
            "outcome": "exited",
            "exit_code": 0,
            "error": None,
            "actor_catalog_identity": actor.catalog_identity,
            "actor_identity": actor.actor_urn,
            "triggering_event_id": str(triggering_event["id"]),
            "attempt": attempt,
            "lifecycle_stage": "host-runtime-finalized",
            "checkpoint_updated_at_unix": 100.0 + len(self.calls),
            "protocol_result": {"stop_reason": "end_turn", "usage": None},
            "session_completed": True,
            "acp_session_metadata": {"session_id": f"offline-session-{len(self.calls)}"},
        }
        log_path = log_dir / f"{job_id}.json"
        log_path.write_text(json.dumps(details), encoding="utf-8")
        (log_dir / f"{job_id}.checkpoint.json").write_text(json.dumps(details), encoding="utf-8")
        return JobResult(
            job_id=job_id,
            outcome="exited",
            exit_code=0,
            error=None,
            log_path=log_path,
            started_at=100.0,
            finished_at=101.0,
            session_completed=True,
            acp_session_metadata={"session_id": f"offline-session-{len(self.calls)}"},
        )


def make_job_context(*, triggering_event, job_id, workdir_root, secret):
    workdir = Path(workdir_root) / job_id
    workdir.mkdir(parents=True, exist_ok=True)
    return GatekeeperContext(
        workdir=workdir,
        repository="example/repository",
        base_branch="main",
        base_commit="0123456789abcdef0123456789abcdef01234567",
        submission_event=triggering_event,
        mechanical_report={"input_characters": 20, "explicit_references": [], "hard_failures": []},
        prepare_receipt={"credential_scan": {"token_occurrences": 0}},
        prompt="prompt",
    )


def patched_boundaries():
    return (
        unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
        unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_gatekeeper_input", side_effect=make_job_context),
        unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator),
    )


class CheckpointTerminalityFaultInjectionTest(unittest.TestCase):
    def with_boundaries(self, fn):
        secret_patch, prepare_patch, mediator_patch = patched_boundaries()
        with secret_patch, prepare_patch, mediator_patch:
            return fn()

    def assert_cleanup_death(self, fn):
        def die_instead_of_cleanup(context):
            raise SimulatedProcessDeath("injected violent death after verdict publication, before cleanup/outcome")

        with unittest.mock.patch(
            "ai_factory_runtime.dispatcher.cleanup_gatekeeper_input", side_effect=die_instead_of_cleanup
        ), self.assertRaises(SimulatedProcessDeath):
            fn()

    def assert_validation_death_once(self, fn):
        real_validate = dispatcher_module.validate_gatekeeper_verdict_artifact
        validations = {"count": 0}

        def validate_then_die(document, **kwargs):
            validations["count"] += 1
            valid, reason = real_validate(document, **kwargs)
            if validations["count"] == 1 and valid:
                raise SimulatedProcessDeath("injected violent death after artifact capture/validation, before verdict publication")
            return valid, reason

        with unittest.mock.patch(
            "ai_factory_runtime.dispatcher.validate_gatekeeper_verdict_artifact", side_effect=validate_then_die
        ), self.assertRaises(SimulatedProcessDeath):
            fn()

    def test_stale_checkpoint_after_resolution_is_inert_and_redispatch_executes_fresh(self):
        """Round-3 reproduction: uncertain verdict publication -> crash before
        cleanup/outcome -> startup escalation -> human redispatch. The old
        checkpointed artifact belongs to the superseded generation, so the
        redispatch must run the gatekeeper again instead of recovering it."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7501)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "buildable")]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = CheckpointingSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            secret_patch, prepare_patch, mediator_patch = patched_boundaries()
            with secret_patch, prepare_patch, mediator_patch:
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                real_cleanup = __import__("ai_factory_runtime.dispatcher", fromlist=["cleanup_gatekeeper_input"]).cleanup_gatekeeper_input
                cleanup_calls = {"count": 0}

                def die_instead_of_cleanup(context):
                    cleanup_calls["count"] += 1
                    if cleanup_calls["count"] == 1:
                        raise SimulatedProcessDeath("injected violent death after verdict publication, before cleanup/outcome")
                    return real_cleanup(context)

                with unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.cleanup_gatekeeper_input", side_effect=die_instead_of_cleanup
                ), self.assertRaises(SimulatedProcessDeath):
                    dispatcher.process_one_due_job()

            self.assertEqual(len(runtime.calls), 1)
            record = dispatcher.store.records[submission["id"]]
            self.assertEqual(record["status"], "running", "process death occurred before outcome application")
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1)
            lifecycle_checkpoints = list((Path(tmp) / "job-logs").glob(f"{submission['id']}-attempt-*.lifecycle.json"))
            self.assertEqual(len(lifecycle_checkpoints), 1)
            self.assertTrue((Path(runtime.calls[0]["workdir"]) / VERDICT_FILENAME).is_file())

            # Restart with a fresh dispatcher object/store projection, as the
            # real startup path does. Startup correctly folds the bus-visible
            # unresolved uncertain verdict into escalation without rerunning.
            restarted = make_correction_dispatcher(tmp, bus, publisher, runtime)
            restarted.reconcile_interrupted_records()
            restarted_record = restarted.store.records[submission["id"]]
            self.assertEqual(restarted_record["status"], "escalated")
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1)

            resolution = resolution_for(interventions[0], number=7502)
            bus.events.append(resolution)
            self.assertEqual(restarted.handle_event(resolution), "resolution-applied")
            self.assertEqual(restarted.store.records[submission["id"]]["status"], "scheduled")

            secret_patch, prepare_patch, mediator_patch = patched_boundaries()
            with secret_patch, prepare_patch, mediator_patch:
                outcome = restarted.execute_record(restarted.store.records[submission["id"]])

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(
                len(runtime.calls),
                2,
                "the human-approved redispatch must execute a fresh gatekeeper judgment; recovering the superseded checkpoint is the round-3 defect",
            )
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual([event["data"]["verdict"] for event in verdicts], ["uncertain", "buildable"])
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)
            self.assertEqual(restarted.store.records[submission["id"]]["status"], "succeeded")

    def test_unpublished_current_generation_checkpoint_recovers_without_rerun(self):
        """MP-21 protection preserved: crash after artifact capture but before
        publication leaves an unpublished current-generation artifact. Startup
        resumption may recover that artifact and must not re-run the agent."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7511)
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = CheckpointingSemanticRuntime(tmp, [artifact_for(submission, "buildable")])
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def first_cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                dispatcher.process_one_due_job()

            self.with_boundaries(lambda: self.assert_validation_death_once(first_cycle))
            self.assertEqual(len(runtime.calls), 1)
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 0, "death happened before verdict publication")
            self.assertEqual(dispatcher.store.records[submission["id"]]["status"], "running")
            self.assertTrue((Path(runtime.calls[0]["workdir"]) / VERDICT_FILENAME).is_file())

            restarted = make_correction_dispatcher(tmp, bus, publisher, runtime)
            restarted.reconcile_interrupted_records()
            self.assertEqual(restarted.store.records[submission["id"]]["status"], "scheduled")

            outcome = self.with_boundaries(lambda: restarted.execute_record(restarted.store.records[submission["id"]]))

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 1, "the captured current-generation artifact must be reused, not re-executed")
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 1)
            self.assertEqual(verdicts[0]["data"]["verdict"], "buildable")
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)
            self.assertEqual(restarted.store.records[submission["id"]]["status"], "succeeded")

    def test_truly_unpublished_graceful_failure_cannot_recover_cleaned_artifact_and_retries_fresh(self):
        """Ordinary retry cell: when the publication truly never reached the bus,
        the graceful failure path cleans the workdir. Runtime/lifecycle
        checkpoints alone are insufficient recovery evidence, so the retry must
        execute fresh work exactly once more."""
        from tests.test_mp25_ambiguous_publication import AmbiguousOncePublisher

        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7517)
            bus = InMemoryBus([submission])
            publisher = AmbiguousOncePublisher(bus, land_before_error=False)
            runtime = CheckpointingSemanticRuntime(tmp, [artifact_for(submission, "buildable")])
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                self.assertEqual(dispatcher.process_one_due_job(), "retry-scheduled")
                return dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            outcome = self.with_boundaries(cycle)

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 2, "without a retained verdict artifact there is no completed work to reuse")
            self.assertFalse((Path(runtime.calls[0]["workdir"]) / VERDICT_FILENAME).exists())
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual(len(verdicts), 1)
            self.assertEqual(verdicts[0]["data"]["verdict"], "buildable")
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)

    def test_post_redispatch_unpublished_checkpoint_wins_over_stale_generation_without_third_run(self):
        """Mixed-checkpoint cell: a stale superseded artifact and a fresh
        unpublished post-resolution artifact both survive. Recovery must ignore
        the stale generation, reuse the fresh generation, and avoid a third
        semantic execution."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7521)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "buildable")]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = CheckpointingSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def first_cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                dispatcher.process_one_due_job()

            # First generation: verdict reached the bus, then death retained the
            # whole checkpoint/workdir set before outcome application.
            self.with_boundaries(lambda: self.assert_cleanup_death(first_cycle))
            first_restart = make_correction_dispatcher(tmp, bus, publisher, runtime)
            first_restart.reconcile_interrupted_records()
            self.assertEqual(first_restart.store.records[submission["id"]]["status"], "escalated")
            intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
            resolution = resolution_for(intervention, number=7522)
            bus.events.append(resolution)
            self.assertEqual(first_restart.handle_event(resolution), "resolution-applied")

            # Second generation: the fresh agent completes and captures a
            # buildable artifact, but death happens before that verdict is
            # published. Now BOTH the stale first-generation artifact and the
            # fresh second-generation artifact survive on disk.
            def second_cycle():
                first_restart.execute_record(first_restart.store.records[submission["id"]])

            self.with_boundaries(lambda: self.assert_validation_death_once(second_cycle))
            self.assertEqual(len(runtime.calls), 2)
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1, "the fresh verdict was not published before death")
            self.assertTrue((Path(runtime.calls[0]["workdir"]) / VERDICT_FILENAME).is_file(), "stale generation artifact retained")
            self.assertTrue((Path(runtime.calls[1]["workdir"]) / VERDICT_FILENAME).is_file(), "fresh generation artifact retained")

            second_restart = make_correction_dispatcher(tmp, bus, publisher, runtime)
            second_restart.reconcile_interrupted_records()
            self.assertEqual(
                second_restart.store.records[submission["id"]]["status"],
                "scheduled",
                "the superseded uncertain verdict is not terminal proof after resolution",
            )
            outcome = self.with_boundaries(lambda: second_restart.execute_record(second_restart.store.records[submission["id"]]))

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 2, "recovery must reuse the fresh current-generation checkpoint, not run a third agent")
            verdicts = bus_events_of(bus, VERDICT_TYPE)
            self.assertEqual([event["data"]["verdict"] for event in verdicts], ["uncertain", "buildable"])
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)
            self.assertEqual(second_restart.store.records[submission["id"]]["status"], "succeeded")

    def test_early_noise_resolution_before_fresh_verdict_does_not_invalidate_current_checkpoint(self):
        """Ordering sharp edge closed causally: a duplicate resolution ordered
        while the redispatched generation is still running cannot supersede a
        verdict that does not exist yet. It therefore must not rekey or discard
        that generation's captured checkpoint."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7527)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "buildable")]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = CheckpointingSemanticRuntime(tmp, artifacts)
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            def first_cycle():
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                return dispatcher.process_one_due_job()

            self.assertEqual(self.with_boundaries(first_cycle), "escalated")
            intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
            resolution = resolution_for(intervention, number=7528)
            bus.events.append(resolution)
            self.assertEqual(dispatcher.handle_event(resolution), "resolution-applied")

            def fresh_cycle():
                dispatcher.execute_record(dispatcher.store.records[submission["id"]])

            self.with_boundaries(lambda: self.assert_validation_death_once(fresh_cycle))
            self.assertEqual(len(runtime.calls), 2)
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1)

            # Operator noise: the same subject-idempotent intervention is
            # resolved again before the fresh verdict exists. Terminality still
            # treats only resolutions after a verdict as superseding that
            # verdict; this premature fact must not rekey the in-flight generation.
            premature = resolution_for(intervention, number=7529)
            bus.events.append(premature)
            self.assertEqual(dispatcher.handle_event(premature), "resolution-unmatched")

            restarted = make_correction_dispatcher(tmp, bus, publisher, runtime)
            restarted.reconcile_interrupted_records()
            self.assertEqual(restarted.store.records[submission["id"]]["status"], "scheduled")
            outcome = self.with_boundaries(lambda: restarted.execute_record(restarted.store.records[submission["id"]]))

            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 2, "premature resolution noise must not discard the current generation's completed work")
            self.assertEqual([event["data"]["verdict"] for event in bus_events_of(bus, VERDICT_TYPE)], ["uncertain", "buildable"])
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)

    def test_startup_reconciliation_terminal_states_do_not_use_checkpointed_artifacts(self):
        """Startup trigger × terminal states: when the verdict is already bus
        reality, positive/negative/unresolved-uncertain terminality is applied
        from the bus without runtime re-execution or checkpoint republication."""
        cases = [
            ("buildable", "succeeded", 1, 0),
            ("not-buildable", "succeeded", 0, 0),
            ("uncertain", "escalated", 0, 1),
        ]
        for offset, (verdict, expected_status, expected_pitches, expected_interventions) in enumerate(cases):
            with self.subTest(verdict=verdict), tempfile.TemporaryDirectory() as tmp:
                submission = submission_event(number=7531 + offset * 10)
                bus = InMemoryBus([submission])
                publisher = CleanBusPublisher(bus)
                runtime = CheckpointingSemanticRuntime(tmp, [artifact_for(submission, verdict)])
                dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

                def first_cycle():
                    self.assertEqual(dispatcher.handle_event(submission), "accepted")
                    dispatcher.process_one_due_job()

                self.with_boundaries(lambda: self.assert_cleanup_death(first_cycle))
                self.assertEqual(len(runtime.calls), 1)
                self.assertEqual(dispatcher.store.records[submission["id"]]["status"], "running")

                restarted = make_correction_dispatcher(tmp, bus, publisher, runtime)
                restarted.reconcile_interrupted_records()

                self.assertEqual(restarted.store.records[submission["id"]]["status"], expected_status)
                self.assertEqual(len(runtime.calls), 1, "bus-terminal startup reconciliation must not re-execute")
                self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1, "checkpoint recovery must not republish a bus-visible verdict")
                self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), expected_pitches)
                self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), expected_interventions)

    def test_post_redispatch_fresh_terminal_verdict_startup_reconciliation_matrix(self):
        """Post-redispatch trigger × fresh terminal states: if the fresh run's
        verdict reached the bus before death, startup selects that fresh
        verdict (not the superseded first uncertain one) and applies exactly
        its outcome without another execution."""
        cases = [
            ("buildable", "succeeded", 1, 1),
            ("not-buildable", "succeeded", 0, 1),
            ("uncertain", "escalated", 0, 1),
        ]
        for offset, (fresh_verdict, expected_status, expected_pitches, expected_interventions) in enumerate(cases):
            with self.subTest(fresh_verdict=fresh_verdict), tempfile.TemporaryDirectory() as tmp:
                submission = submission_event(number=7551 + offset * 10)
                artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, fresh_verdict)]
                bus = InMemoryBus([submission])
                publisher = CleanBusPublisher(bus)
                runtime = CheckpointingSemanticRuntime(tmp, artifacts)
                dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

                def first_cycle():
                    self.assertEqual(dispatcher.handle_event(submission), "accepted")
                    return dispatcher.process_one_due_job()

                self.assertEqual(self.with_boundaries(first_cycle), "escalated")
                intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
                resolution = resolution_for(intervention, number=7552 + offset * 10)
                bus.events.append(resolution)
                self.assertEqual(dispatcher.handle_event(resolution), "resolution-applied")

                def fresh_cycle():
                    dispatcher.execute_record(dispatcher.store.records[submission["id"]])

                self.with_boundaries(lambda: self.assert_cleanup_death(fresh_cycle))
                self.assertEqual(len(runtime.calls), 2)
                self.assertEqual(dispatcher.store.records[submission["id"]]["status"], "running")
                self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 2)

                restarted = make_correction_dispatcher(tmp, bus, publisher, runtime)
                restarted.reconcile_interrupted_records()

                self.assertEqual(restarted.store.records[submission["id"]]["status"], expected_status)
                self.assertEqual(len(runtime.calls), 2, "startup must reconcile the fresh bus verdict rather than execute again")
                self.assertEqual([event["data"]["verdict"] for event in bus_events_of(bus, VERDICT_TYPE)], ["uncertain", fresh_verdict])
                self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), expected_pitches)
                self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), expected_interventions)

    def test_generation_boundary_ordering_semantics(self):
        """Pure ordering proof for generation keys: the first resolution after
        an unresolved uncertain verdict opens a generation; noise while waiting
        for the next verdict does not rekey it; a resolution after the next
        uncertain verdict does."""
        from ai_factory_runtime.dispatcher import select_gatekeeper_redispatch_boundary

        submission = submission_event(number=7571)
        u1 = verdict_event(submission, "uncertain", number=7572)
        u2 = verdict_event(submission, "uncertain", number=7576)
        intervention = construct_event(
            type=INTERVENTION_REQUESTED,
            source="urn:ai-factory:producer:test",
            actor="urn:ai-factory:actor:test.dispatcher",
            caused_by=u1,
            subject=f"gatekeeper-uncertainty/{submission['id']}",
            data={"summary": "uncertain", "context": "offline ordering test", "options": ["redispatch"]},
            id="00000000-0000-0000-0000-000000007573",
            time="2026-01-02T03:04:07Z",
        )
        r1 = resolution_for(intervention, number=7574)
        noise = resolution_for(intervention, number=7575)
        r2 = resolution_for(intervention, number=7577)
        expected_types = {VERDICT_TYPE}
        boundary = lambda documents: select_gatekeeper_redispatch_boundary(documents, submission["id"], expected_types)

        self.assertIsNone(boundary([submission, u1, intervention]))
        self.assertEqual(boundary([submission, u1, intervention, r1]), r1["id"])
        self.assertEqual(
            boundary([submission, u1, intervention, r1, noise]),
            r1["id"],
            "a second resolution before the next uncertain generation cannot supersede a nonexistent verdict and must not rekey recovery",
        )
        self.assertEqual(boundary([submission, u1, intervention, r1, noise, u2]), r1["id"])
        self.assertEqual(boundary([submission, u1, intervention, r1, noise, u2, r2]), r2["id"])

        other_submission = submission_event(number=7578)
        other_intervention = dict(intervention)
        other_intervention["subject"] = f"gatekeeper-uncertainty/{other_submission['id']}"
        other_intervention["id"] = "00000000-0000-0000-0000-000000007579"
        cross_noise = resolution_for(other_intervention, number=7580)
        self.assertEqual(boundary([submission, u1, intervention, cross_noise]), None)

    def test_startup_validate_enforces_single_partition_ordering_invariant(self):
        """Terminality ordering is meaningful only on a single-partition topic;
        startup must fail closed if broker metadata violates that invariant."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7581)
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = CheckpointingSemanticRuntime(tmp, [artifact_for(submission, "buildable")])
            dispatcher = make_correction_dispatcher(tmp, bus, publisher, runtime)

            class MetadataConsumer:
                def __init__(self, partitions):
                    self.partitions = partitions

                def subscribe(self, topics, on_assign=None):
                    pass

                def list_topics(self, topic, timeout):
                    partition_metadata = {partition: object() for partition in self.partitions}
                    topic_metadata = type("TopicMetadata", (), {"error": None, "partitions": partition_metadata})()
                    return type("Metadata", (), {"topics": {topic: topic_metadata}})()

            with unittest.mock.patch("ai_factory_runtime.dispatcher.check_docker_available", return_value=None):
                dispatcher._consumer = MetadataConsumer([0])
                dispatcher.startup_validate()

                multi = make_correction_dispatcher(tmp, bus, publisher, runtime)
                multi._consumer = MetadataConsumer([0, 1])
                with self.assertRaisesRegex(DispatcherError, "exactly one partition"):
                    multi.startup_validate()


if __name__ == "__main__":
    unittest.main()
