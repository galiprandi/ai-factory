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

from ai_factory_runtime import JobResult
from ai_factory_runtime.dispatcher import INTERVENTION_REQUESTED, PITCH_APPROVED
from ai_factory_runtime.gatekeeper import GatekeeperContext, VERDICT_FILENAME

from tests.test_dispatcher_gatekeeper import submission_event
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

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None):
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


if __name__ == "__main__":
    unittest.main()
