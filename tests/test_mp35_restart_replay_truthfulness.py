"""MP-35 regression suite: restart/replay must never resurrect completed or resolved work.

Each test replays a recorded bus history through a freshly constructed
dispatcher — an honest restart simulation: new process objects, empty local
dedup store, the bus replay as the only cross-restart witness. The empirical
done criteria of the pitch map to:

(a) merged-delivery chain is never redispatched;
(b) one intake never yields two gatekeeper executions across restart, hence
    never two pitch.approved facts;
(c) resolved interventions never re-escalate; an unresolved intervention plus
    restart still yields exactly one escalation total;
(d) resolution-redispatch of genuinely incomplete work still fires — the
    truthfulness mechanism never suppresses legitimate retries.

Test doubles stay confined to external boundaries (repository acquisition,
container runtime, network transport); dispatcher/store/event-construction
code paths run unmocked, matching the established MP-25 harness style.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from uuid import UUID

from ai_factory_events import construct_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.dispatcher import (
    INTERVENTION_REQUESTED,
    INTERVENTION_RESOLVED,
    PITCH_APPROVED,
)
from ai_factory_runtime.gatekeeper import VERDICT_FILENAME
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_gatekeeper import submission_event
from tests.test_mp25_ambiguous_publication import FakeMediator, InMemoryBus
from tests.test_mp25_redispatch_reconciliation import (
    CleanBusPublisher,
    artifact_for,
    bus_events_of,
    resolution_for,
)
from tests.test_dispatcher_audit import implementation_event, audit_event, pitch_event, fixed_uuid

VERDICT_TYPE = "ai_factory.intake.verdict_recorded.v1"
MERGE_COMPLETED_V1 = "ai_factory.merge.completed.v1"
COMMIT = "ab" * 20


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


class RecordingRuntime:
    """Runtime boundary writing a real verdict artifact per invocation."""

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


def make_gatekeeper_context(tmp: str):
    from ai_factory_runtime.gatekeeper import GatekeeperContext

    def factory(*, triggering_event, job_id, workdir_root, secret):
        workdir = Path(tmp) / f"intake-{job_id}"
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

    return factory


def gatekeeper_boundaries(tmp: str):
    return (
        unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
        unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_gatekeeper_input", side_effect=make_gatekeeper_context(tmp)),
        unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator),
    )


def merge_completed(number: int, caused_by: dict, *, commit: str = COMMIT) -> dict:
    return construct_event(
        type=MERGE_COMPLETED_V1,
        source="urn:ai-factory:producer:actor-runtime",
        actor="urn:ai-factory:actor:merger.devin",
        caused_by=caused_by,
        subject=f"merge/{caused_by['id']}",
        data={
            "repository": "owner/repo",
            "summary": "merged",
            "branch": "ai-factory/x",
            "merge_commit": "ef" * 20,
            "commit": commit,
            "pr_number": 7,
            "pr_url": "https://x/7",
        },
        id=fixed_uuid(number),
        time="2026-01-02T03:04:09Z",
    )


def abandoned_resolution_for(intervention: dict, number: int) -> dict:
    return construct_event(
        type=INTERVENTION_RESOLVED,
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        caused_by=intervention,
        data={
            "resolution": "Operator reviewed and abandoned this work item as superseded.",
            "chosen_option": "abandon this work item",
        },
        id=str(UUID(int=number)),
        time="2026-01-02T03:04:10Z",
    )


def intervention_event(number: int, caused_by: dict, *, subject: str) -> dict:
    return construct_event(
        type=INTERVENTION_REQUESTED,
        source="urn:ai-factory:producer:actor-dispatcher",
        actor="urn:ai-factory:actor:dispatcher",
        caused_by=caused_by,
        subject=subject,
        data={
            "summary": "offline test escalation",
            "context": "recorded bus history escalation",
            "options": ["approve re-dispatch of the original triggering event", "abandon this work item"],
        },
        id=str(UUID(int=number)),
        time="2026-01-02T03:04:08Z",
    )


class MergedChainNeverRedispatchedTest(unittest.TestCase):
    """Done criterion (a): bus history with a complete merged chain + restart
    converges to zero new actions for that chain — the zombie-chain regression."""

    def test_merged_chain_pitch_replay_folds_at_acceptance_and_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event(number=2001)
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            merge = merge_completed(3007, audit)
            bus = InMemoryBus([p, impl, audit, merge])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [])
            restarted = make_dispatcher(tmp, bus, publisher, runtime)

            # Restart replay redelivers the historical pitch. Acceptance must
            # fold it — either through the direct-causation index (the first
            # implementation is pitch-caused) or through transitive chain
            # truth; both are bus-derived truthfulness folds. The critical
            # assertion is zero new actions for the completed chain.
            self.assertIn(restarted.handle_event(p), {"deduplicated", "deduplicated-terminal-chain"})
            self.assertEqual(runtime.calls, [], "no builder execution for a merged chain")
            self.assertEqual(len(bus.events), 4, "zero new facts for the completed chain")

    def test_merged_correction_chain_mid_chain_facts_fold_transitively(self):
        """The transitive-only gap: correction-cycle chains carry their merge
        proof several causation hops away from every replayable trigger, so
        direct-causation indexing alone cannot see it."""
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event(number=2001)
            impl1 = implementation_event(3001, p)
            reject = audit_event(3002, impl1, verdict="reject")
            # Correction-cycle implementation is caused by the REJECTING
            # audit, not the pitch — the causal chain shape that defeated
            # direct-causation indexing in production.
            impl2 = implementation_event(3003, reject)
            passed = audit_event(3004, impl2, verdict="pass")
            merge = merge_completed(3007, passed)
            bus = InMemoryBus([p, impl1, reject, impl2, passed, merge])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [])
            restarted = make_dispatcher(tmp, bus, publisher, runtime)

            # A duplicate pass audit fact for the second implementation —
            # exactly the kafka-replay duplication shape — must fold through
            # transitive truth: nothing is directly caused by its fresh id.
            duplicate_audit = audit_event(3008, impl2, verdict="pass")
            bus.events.append(duplicate_audit)
            self.assertEqual(restarted.handle_event(duplicate_audit), "deduplicated-terminal-chain")
            self.assertEqual(runtime.calls, [], "no merger re-arbitration for a merged chain")
            self.assertEqual(
                [event for event in bus.events if event.get("type") == MERGE_COMPLETED_V1],
                [merge],
                "exactly one merge completion ever exists for the chain",
            )

    def test_merged_chain_resolution_redispatch_is_terminal_zombie_work(self):
        """The production zombie: a resolved intervention whose redispatch was
        armed, but the chain's delivery already merged meanwhile. The
        redispatch must fold, never re-execute."""
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event(number=2001)
            escalation = intervention_event(3010, p, subject=f"dispatcher-retry-exhaustion/{p['id']}")
            resolution = resolution_for(escalation, number=3011)
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            merge = merge_completed(3007, audit)
            bus = InMemoryBus([p, escalation, resolution, impl, audit, merge])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [])

            # First dispatcher incarnation consumes the resolution and arms
            # the redispatch into its local store.
            first = make_dispatcher(tmp, bus, publisher, runtime)
            self.assertEqual(first.handle_event(resolution) , "resolution-unmatched")
            # No local escalation record exists (fresh store), so craft the
            # armed-redispatch state the way a pre-restart incarnation would
            # have left it: escalated record whose resolution re-arms it.
            record, _created = first.store.add_trigger(p, now=100.0)
            first.store.update_record(str(record["event_id"]), status="escalated", intervention_request_id=escalation["id"])
            self.assertEqual(first.handle_event(resolution), "resolution-applied")
            self.assertEqual(first.store.records[p["id"]]["status"], "scheduled")

            # Restart: fresh process objects, same bus, same armed store.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store  # the local store is durable; the process is not
            outcome = restarted.execute_record(restarted.store.records[p["id"]])
            self.assertEqual(outcome, "folded-terminal-chain")
            self.assertEqual(runtime.calls, [], "merged chain redispatch must never re-execute the builder")
            self.assertEqual(restarted.store.records[p["id"]]["status"], "succeeded")
            self.assertEqual(len(bus.events), 6, "zero new facts for zombie work")


class SingleGatekeeperExecutionAcrossRestartTest(unittest.TestCase):
    """Done criterion (b): one intake + restart mid-gatekeeper yields exactly
    one verdict total, never two pitch.approved facts."""

    def test_restart_after_verdict_publication_folds_without_second_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7601)
            artifact = artifact_for(submission, "buildable")
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [artifact])
            first = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                self.assertEqual(first.handle_event(submission), "accepted")
                outcome = first.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 1)
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)

            # Restart: the intake submission redelivers from the bus. The
            # verdict and the positive pitch are already bus reality.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            self.assertEqual(restarted.handle_event(submission), "deduplicated")
            outcome = restarted.process_one_due_job()
            self.assertEqual(outcome, "no-due-job")
            self.assertEqual(len(runtime.calls), 1, "no second gatekeeper execution across restart")
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1, "exactly one verdict total")
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1, "never two pitch.approved forks for one intake")

    def test_restart_mid_gatekeeper_with_landed_verdict_never_double_processes(self):
        """Kill after verdict write but before outcome application: restart
        reconciles the landed verdict and applies its outcome exactly once."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7611)
            artifact = artifact_for(submission, "buildable")
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [artifact])
            first = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                self.assertEqual(first.handle_event(submission), "accepted")
                # Simulate death mid-window: job ran, verdict published, but
                # the record is left running (the interruption witness).
                first.process_one_due_job()
                first.store.update_record(submission["id"], status="running")

            # Restart with the durable store but a fresh process. Startup
            # reconciliation must fold to the bus verdict — not re-execute.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            restarted.reconcile_interrupted_records()
            self.assertEqual(restarted.store.records[submission["id"]]["status"], "succeeded")
            self.assertEqual(len(runtime.calls), 1, "reconciliation re-applies outcome without re-execution")
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1)
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)


class EscalationTruthfulnessAcrossRestartTest(unittest.TestCase):
    """Done criterion (c): resolved interventions never re-escalate;
    unresolved intervention + restart yields exactly one escalation total."""

    def test_unresolved_intervention_restart_republishes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7621)
            artifact = artifact_for(submission, "uncertain")
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [artifact, artifact])
            first = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                first.handle_event(submission)
                outcome = first.process_one_due_job()
            self.assertEqual(outcome, "escalated")
            interventions = bus_events_of(bus, INTERVENTION_REQUESTED)
            self.assertEqual(len(interventions), 1)

            # Restart with the escalation UNRESOLVED on the bus. Replay of
            # the intake submission must not produce a second escalation.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            self.assertIn(restarted.handle_event(submission), {"deduplicated", "deduplicated-terminal-chain"})
            outcome = restarted.process_one_due_job()
            self.assertEqual(outcome, "no-due-job")
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 1, "exactly one escalation total across restart")
            self.assertEqual(len(runtime.calls), 1, "no re-execution while parked before the human")

    def test_abandoned_intervention_never_redispatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7631)
            artifact = artifact_for(submission, "uncertain")
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [artifact, artifact])
            first = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                first.handle_event(submission)
                first.process_one_due_job()
            intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]

            abandonment = abandoned_resolution_for(intervention, number=7632)
            bus.events.append(abandonment)
            self.assertEqual(first.handle_event(abandonment), "resolution-applied")
            record = first.store.records[submission["id"]]
            self.assertEqual(record["status"], "abandoned", "abandonment is terminal — the record never re-arms")

            # Restart replay: nothing may re-drive the abandoned chain.
            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            outcome = restarted.process_one_due_job()
            self.assertEqual(outcome, "no-due-job")
            self.assertEqual(len(runtime.calls), 1, "abandoned work never re-executes")
            self.assertEqual(len(bus_events_of(bus, INTERVENTION_REQUESTED)), 1)

    def test_interrupted_reconciliation_binds_active_generation_not_history(self):
        """Generation misbinding regression: an interrupted redispatched run
        must NOT reconcile against the already-resolved first-generation
        intervention. The resolution of generation one belongs to generation
        one; the interrupted generation two has no escalation of its own and
        must resume as incomplete work."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7641)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "uncertain")]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, artifacts)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                first.handle_event(submission)
                first.process_one_due_job()
            intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
            resolution = resolution_for(intervention, number=7642)
            bus.events.append(resolution)
            first.handle_event(resolution)

            # The redispatched generation starts and is killed mid-run:
            # status running, no verdict and no escalation of generation two.
            first.store.update_record(submission["id"], status="running")

            restarted = make_dispatcher(tmp, bus, publisher, runtime)
            restarted.store = first.store
            restarted.reconcile_interrupted_records()
            record = restarted.store.records[submission["id"]]
            self.assertEqual(
                record["status"],
                "scheduled",
                "the resolved historical intervention must not capture generation two; incomplete work resumes",
            )
            self.assertNotEqual(
                record.get("intervention_request_id"),
                intervention["id"],
                "reconciliation must not misbind the closed generation's intervention",
            )


class LegitimateRedispatchNotSuppressedTest(unittest.TestCase):
    """Done criterion (d): resolution-redispatch of genuinely incomplete work
    still fires — truthfulness cuts both ways, no over-correction."""

    def test_redispatch_of_incomplete_gatekeeper_work_executes_fresh_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7651)
            artifacts = [artifact_for(submission, "uncertain"), artifact_for(submission, "buildable")]
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, artifacts)
            first = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                first.handle_event(submission)
                self.assertEqual(first.process_one_due_job(), "escalated")
                intervention = bus_events_of(bus, INTERVENTION_REQUESTED)[0]
                resolution = resolution_for(intervention, number=7652)
                bus.events.append(resolution)
                first.handle_event(resolution)

                # Restart before the redispatched run: the armed record must
                # still execute — the work is genuinely incomplete.
                restarted = make_dispatcher(tmp, bus, publisher, runtime)
                restarted.store = first.store
                outcome = restarted.execute_record(restarted.store.records[submission["id"]])
            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 2, "legitimate redispatch of incomplete work must re-execute")
            self.assertEqual(len(bus_events_of(bus, PITCH_APPROVED)), 1)

    def test_unconsumed_failed_work_still_retries(self):
        """No bus consequence at all: a failed job with genuine failure and no
        recorded output MUST be re-driven — the terminal fold is not a retry
        suppressor."""
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event(number=7661)
            artifact = artifact_for(submission, "buildable")
            bus = InMemoryBus([submission])
            publisher = CleanBusPublisher(bus)

            class FailingThenSucceedingRuntime(RecordingRuntime):
                def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
                    if len(self.calls) == 0:
                        self.calls.append({"attempt": attempt, "job_id": job_id})
                        return JobResult(
                            job_id=job_id or "failing",
                            outcome="exit-error",
                            exit_code=1,
                            error="container died",
                            log_path=Path(self.tmp) / "job-logs" / "fail.json",
                            started_at=100.0,
                            finished_at=101.0,
                        )
                    return super().run_job(actor, triggering_event, attempt=attempt, delivery=delivery, mediator_url=mediator_url, job_id=job_id)

            runtime = FailingThenSucceedingRuntime(tmp, [artifact])
            dispatcher = make_dispatcher(tmp, bus, publisher, runtime)
            secret_patch, prepare_patch, mediator_patch = gatekeeper_boundaries(tmp)
            with secret_patch, prepare_patch, mediator_patch:
                dispatcher.handle_event(submission)
                first = dispatcher.process_one_due_job()
                self.assertEqual(first, "retry-scheduled")
                record = dispatcher.store.records[submission["id"]]
                record["next_attempt_at"] = 0.0
                second = dispatcher.execute_record(record)
            self.assertEqual(second, "succeeded", "genuinely failed unconsumed work must retry to completion")
            self.assertEqual(len(runtime.calls), 2)
            self.assertEqual(len(bus_events_of(bus, VERDICT_TYPE)), 1)


if __name__ == "__main__":
    unittest.main()
