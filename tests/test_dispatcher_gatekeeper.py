"""Offline tests for MP-25 gatekeeper dispatcher lifecycle and outcome wiring."""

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
from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.dispatcher import INTERVENTION_REQUESTED, PITCH_APPROVED
from ai_factory_runtime.gatekeeper import GatekeeperContext, VERDICT_FILENAME
from ai_factory_runtime.store import DispatcherStore


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def submission_event(work_text: str | None = None, number: int = 7101) -> dict:
    return construct_event(
        type="ai_factory.intake.submitted.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={
            "title": "offline gatekeeper submission",
            "work_text": work_text if work_text is not None else "Add a tiny observable behavior with explicit acceptance.",
            "target_repository": "example/repository",
            "base_branch": "main",
        },
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


def verdict_event(submission: dict, verdict: str, number: int = 7151) -> dict:
    feedback = []
    if verdict != "buildable":
        feedback = [
            {
                "kind": "ambiguity" if verdict == "uncertain" else "missing-requirement",
                "message": "The externally observable boundary is not specific enough.",
                "action": "Sharpen the exact behavior and acceptance evidence, then resubmit as a new causally linked intake submission.",
            }
        ]
    return construct_event(
        type="ai_factory.intake.verdict_recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:gatekeeper.devin",
        caused_by=submission,
        data={
            "verdict": verdict,
            "summary": "Offline test verdict.",
            "feedback": feedback,
            "mechanical_checks": {"input_characters": 10, "explicit_references": [], "hard_failures": []},
            "submission_title": submission["data"]["title"],
            "target_repository": submission["data"]["target_repository"],
            "base_branch": submission["data"]["base_branch"],
            "base_commit": "0123456789abcdef0123456789abcdef01234567",
        },
        id=fixed_uuid(number),
        time="2026-01-02T03:04:06Z",
    )


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, event):
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(self.published)})()


class FakeMediator:
    def __init__(self, *, publisher, triggering_event, actor_urn):
        self.requests = []

    def start(self):
        return 18999

    def stop(self):
        pass


def make_dispatcher(tmp: str, scanned=(), publisher=None, runtime=None):
    store = DispatcherStore(Path(tmp) / "dedup.json")
    pub = publisher or FakePublisher()
    dispatcher = Dispatcher(
        DispatcherConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("offline.invalid:9092",),
            backoff_seconds=(2.0, 4.0),
            state_path=Path(tmp) / "dedup.json",
            job_log_root=Path(tmp) / "job-logs",
            workdir_root=Path(tmp) / "workdirs",
        ),
        store=store,
        runtime=runtime or unittest.mock.Mock(),
        consumer=object(),
        publisher=pub,
        replay_scanner=lambda: iter(scanned),
        now=lambda: 100.0,
        output=io.StringIO(),
    )
    return dispatcher, pub


def gatekeeper_actor():
    return load_actor_catalog().actor_for_type("ai_factory.intake.submitted.v1")


class GatekeeperOutcomeWiringTest(unittest.TestCase):
    def test_positive_verdict_transposes_verbatim_text_into_exactly_one_pitch_approved(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event("Thin but buildable text.\nSecond line byte-for-byte.")
            verdict = verdict_event(submission, "buildable")
            dispatcher, pub = make_dispatcher(tmp, scanned=[submission, verdict])
            outcome = dispatcher._apply_gatekeeper_outcome(submission, verdict, gatekeeper_actor())
            self.assertEqual(outcome["gatekeeper_outcome"], "positive")
            self.assertTrue(outcome["pitch_created"])
            self.assertEqual(len(pub.published), 1)
            pitch = pub.published[0]
            self.assertEqual(pitch["type"], PITCH_APPROVED)
            self.assertEqual(pitch["causationid"], verdict["id"])
            self.assertEqual(pitch["correlationid"], submission["correlationid"])
            expected_prefix = "---\ntarget_repository: example/repository\nbase_branch: main\n---\n\n"
            self.assertEqual(pitch["data"]["pitch_text"], expected_prefix + submission["data"]["work_text"])

    def test_positive_verdict_reuses_bus_visible_pitch_instead_of_duplicate_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            verdict = verdict_event(submission, "buildable")
            existing_pitch = construct_event(
                type=PITCH_APPROVED,
                source="urn:ai-factory:producer:actor-runtime",
                actor="urn:ai-factory:actor:gatekeeper.devin",
                caused_by=verdict,
                subject=f"intake-build/{submission['id']}",
                data={"title": submission["data"]["title"], "pitch_text": "already published"},
                id=fixed_uuid(7188),
                time="2026-01-02T03:04:07Z",
            )
            dispatcher, pub = make_dispatcher(tmp, scanned=[submission, verdict, existing_pitch])
            outcome = dispatcher._apply_gatekeeper_outcome(submission, verdict, gatekeeper_actor())
            self.assertFalse(outcome["pitch_created"])
            self.assertEqual(outcome["pitch_event"]["id"], existing_pitch["id"])
            self.assertEqual(pub.published, [])

    def test_uncertain_verdict_escalates_through_human_intervention_never_auto_decides(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            verdict = verdict_event(submission, "uncertain")
            dispatcher, pub = make_dispatcher(tmp, scanned=[submission, verdict])
            outcome = dispatcher._apply_gatekeeper_outcome(submission, verdict, gatekeeper_actor())
            self.assertEqual(outcome["gatekeeper_outcome"], "uncertain")
            self.assertEqual(len(pub.published), 1)
            request = pub.published[0]
            self.assertEqual(request["type"], INTERVENTION_REQUESTED)
            self.assertEqual(request["causationid"], verdict["id"])
            self.assertIn("did not auto-decide", request["data"]["context"])
            self.assertNotEqual(request["type"], PITCH_APPROVED)

    def test_negative_verdict_is_terminal_feedback_fact_without_republication(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            verdict = verdict_event(submission, "not-buildable")
            dispatcher, pub = make_dispatcher(tmp, scanned=[submission, verdict])
            outcome = dispatcher._apply_gatekeeper_outcome(submission, verdict, gatekeeper_actor())
            self.assertEqual(outcome["gatekeeper_outcome"], "negative")
            self.assertEqual(pub.published, [])
            self.assertTrue(verdict["data"]["feedback"][0]["action"])

    def test_caused_intake_verdict_does_not_retrigger_gatekeeper_but_pitch_remains_builder_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, _pub = make_dispatcher(tmp)
            submission = submission_event()
            verdict = verdict_event(submission, "buildable")
            self.assertEqual(dispatcher.handle_event(verdict), "caused-fact-ignored")
            pitch = construct_event(
                type=PITCH_APPROVED,
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:gatekeeper.devin",
                caused_by=verdict,
                data={"title": "x", "pitch_text": "---\ntarget_repository: example/repository\nbase_branch: main\n---\n\nwork"},
                id=fixed_uuid(7190),
                time="2026-01-02T03:04:08Z",
            )
            self.assertEqual(dispatcher.handle_event(pitch), "accepted")


class GatekeeperLifecycleTest(unittest.TestCase):
    def context(self, tmp: str, submission: dict, hard_failures: list[str]) -> GatekeeperContext:
        workdir = Path(tmp) / "intake-workdir"
        workdir.mkdir()
        return GatekeeperContext(
            workdir=workdir,
            repository="example/repository",
            base_branch="main",
            base_commit="0123456789abcdef0123456789abcdef01234567",
            submission_event=submission,
            mechanical_report={"input_characters": 20, "explicit_references": [], "hard_failures": hard_failures},
            prepare_receipt={"credential_scan": {"token_occurrences": 0}},
            prompt="prompt",
        )

    def test_objective_mechanical_failure_emits_negative_verdict_without_agent_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event("Modify existing missing/file.py.")
            context = self.context(tmp, submission, ["existing-reference-missing:missing/file.py"])
            runtime = unittest.mock.Mock()
            dispatcher, pub = make_dispatcher(tmp, runtime=runtime)
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", return_value=context
            ):
                result, receipt = dispatcher._run_gatekeeper_lifecycle(gatekeeper_actor(), submission, attempt=1)
            self.assertEqual(result.outcome, "exited")
            self.assertEqual(receipt["verdict"], "not-buildable")
            self.assertTrue(receipt["mechanical_only"])
            runtime.run_job.assert_not_called()
            self.assertEqual(len(pub.published), 1)
            emitted = pub.published[0]
            self.assertEqual(emitted["type"], "ai_factory.intake.verdict_recorded.v1")
            self.assertEqual(emitted["data"]["verdict"], "not-buildable")
            self.assertEqual(emitted["data"]["feedback"][0]["target"], "missing/file.py")
            self.assertNotIn("acp_session_metadata", emitted["data"])

    def test_semantic_verdict_is_validated_and_emitted_with_verbatim_acp_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            context = self.context(tmp, submission, [])
            artifact = {
                "verdict": "buildable",
                "summary": "Concrete bounded change; referenced repository state exists.",
                "feedback": [],
                "reviewed_submission_id": submission["id"],
                "base_commit": context.base_commit,
            }
            metadata = {"wire": {"exact": ["pass", "through"]}, "tokens": 123}

            class Runtime:
                def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
                    (delivery.workdir / VERDICT_FILENAME).write_text(json.dumps(artifact), encoding="utf-8")
                    log = Path(tmp) / "job-logs" / "semantic.json"
                    log.parent.mkdir(parents=True, exist_ok=True)
                    log.write_text("{}", encoding="utf-8")
                    return JobResult(
                        job_id=job_id or "semantic-job",
                        outcome="exited",
                        exit_code=0,
                        error=None,
                        log_path=log,
                        started_at=100.0,
                        finished_at=101.0,
                        session_completed=True,
                        acp_session_metadata=metadata,
                    )

            dispatcher, pub = make_dispatcher(tmp, runtime=Runtime())
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", return_value=context
            ), unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator):
                result, receipt = dispatcher._run_gatekeeper_lifecycle(gatekeeper_actor(), submission, attempt=1)
            self.assertEqual(result.outcome, "exited")
            self.assertEqual(receipt["verdict"], "buildable")
            self.assertFalse(receipt["mechanical_only"])
            emitted = pub.published[0]
            self.assertEqual(emitted["data"]["verdict"], "buildable")
            self.assertEqual(emitted["data"]["acp_session_metadata"], metadata)

    def test_execute_record_uncertain_verdict_reaches_terminal_human_intervention(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            context = self.context(tmp, submission, [])
            artifact = {
                "verdict": "uncertain",
                "summary": "Repository evidence leaves a genuine sufficiency judgment call.",
                "feedback": [
                    {
                        "kind": "uncertainty",
                        "message": "The boundary may or may not be sufficient depending on an unstated interpretation.",
                        "action": "A human must choose the intended interpretation or ask the submitter to sharpen it.",
                    }
                ],
                "reviewed_submission_id": submission["id"],
                "base_commit": context.base_commit,
            }
            scan_events = [submission]

            class Pub:
                def __init__(self):
                    self.published = []

                def publish(self, event):
                    self.published.append(event)
                    scan_events.append(event)
                    return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": len(scan_events)})()

            class Runtime:
                def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
                    (delivery.workdir / VERDICT_FILENAME).write_text(json.dumps(artifact), encoding="utf-8")
                    log = Path(tmp) / "job-logs" / "uncertain.json"
                    log.parent.mkdir(parents=True, exist_ok=True)
                    log.write_text("{}", encoding="utf-8")
                    return JobResult("uncertain-job", "exited", 0, None, log, 100.0, 101.0, session_completed=True)

            pub = Pub()
            dispatcher, _unused = make_dispatcher(tmp, scanned=scan_events, publisher=pub, runtime=Runtime())
            # Replace the fixed iterator factory with one that sees publications appended during execution.
            dispatcher._replay_scanner = lambda: iter(scan_events)
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", return_value=context
            ), unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator):
                self.assertEqual(dispatcher.handle_event(submission), "accepted")
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "escalated")
            record = dispatcher.store.records[submission["id"]]
            self.assertEqual(record["status"], "escalated")
            types = [event["type"] for event in pub.published]
            self.assertEqual(types.count("ai_factory.intake.verdict_recorded.v1"), 1)
            self.assertEqual(types.count(INTERVENTION_REQUESTED), 1)
            self.assertNotIn(PITCH_APPROVED, types)
            self.assertIn("uncertain", pub.published[0]["data"]["verdict"])

    def test_prohibited_semantic_verdict_language_is_non_delivery_and_emits_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            context = self.context(tmp, submission, [])
            artifact = {
                "verdict": "not-buildable",
                "summary": "This is low priority and should not be built.",
                "feedback": [{"kind": "missing-requirement", "message": "x", "action": "y"}],
                "reviewed_submission_id": submission["id"],
                "base_commit": context.base_commit,
            }

            class Runtime:
                def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
                    (delivery.workdir / VERDICT_FILENAME).write_text(json.dumps(artifact), encoding="utf-8")
                    log = Path(tmp) / "job-logs" / "bad.json"
                    log.parent.mkdir(parents=True, exist_ok=True)
                    log.write_text("{}", encoding="utf-8")
                    return JobResult("bad-job", "exited", 0, None, log, 100.0, 101.0, session_completed=True)

            dispatcher, pub = make_dispatcher(tmp, runtime=Runtime())
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", return_value=context
            ), unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator):
                result, receipt = dispatcher._run_gatekeeper_lifecycle(gatekeeper_actor(), submission, attempt=1)
            self.assertEqual(result.outcome, "non-delivery")
            self.assertIsNone(receipt)
            self.assertIn("prohibited", result.error)
            self.assertEqual(pub.published, [])


if __name__ == "__main__":
    unittest.main()
