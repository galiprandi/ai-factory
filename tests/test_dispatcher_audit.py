"""Offline tests for the MP-15 audit lifecycle and correction-loop choreography."""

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
from ai_factory_runtime.audit import AuditContext
from ai_factory_runtime.store import DispatcherStore


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def pitch_event(number: int = 2001) -> dict:
    return construct_event(
        type="ai_factory.pitch.approved.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"title": "test pitch", "pitch_text": "pitch-body"},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


def implementation_event(number: int, caused_by: dict, *, commit: str = "ab" * 20) -> dict:
    return construct_event(
        type="ai_factory.implementation.completed.v1",
        source="urn:ai-factory:producer:actor-runtime",
        actor="urn:ai-factory:actor:builder.devin",
        caused_by=caused_by,
        data={
            "outcome": "completed",
            "summary": "s",
            "repository": "owner/repo",
            "branch": "ai-factory/x",
            "commit": commit,
        },
        id=fixed_uuid(number),
        time="2026-01-02T03:04:06Z",
    )


def audit_event(number: int, caused_by: dict, *, verdict: str, findings: str = "f", commit: str = "ab" * 20) -> dict:
    return construct_event(
        type="ai_factory.audit.completed.v1",
        source="urn:ai-factory:producer:actor-runtime",
        actor="urn:ai-factory:actor:auditor.devin",
        caused_by=caused_by,
        data={"verdict": verdict, "findings": findings, "commit": commit},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:07Z",
    )


class FakeRuntime:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None, progress_callback=None):
        self.calls.append({"attempt": attempt, "delivery": delivery, "job_id": job_id})
        outcome, exit_code = self.results.pop(0)
        return JobResult(
            job_id=job_id or f"fake-{attempt}",
            outcome=outcome,
            exit_code=exit_code,
            error=None,
            log_path=Path(tempfile.gettempdir()) / f"fake-audit-job-{attempt}.json",
            started_at=10.0,
            finished_at=11.0,
        )


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, event):
        self.published.append(event)
        return type("Delivery", (), {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 1})()


class FakeMediator:
    instances = []

    def __init__(self, *, publisher, triggering_event, actor_urn):
        self.requests = []
        FakeMediator.instances.append(self)

    def start(self) -> int:
        return 18999

    def stop(self) -> None:
        pass


def mediator_patch():
    return unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", FakeMediator)


def make_dispatcher(tmp: str, runtime, scanned=(), publisher=None):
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
        runtime=runtime,
        consumer=object(),
        publisher=pub,
        replay_scanner=lambda: iter(scanned),
        now=lambda: 100.0,
        output=io.StringIO(),
    )
    return dispatcher, pub


def fake_audit_context(workdir: Path, implementation: dict, pitch: dict, count: int = 1) -> AuditContext:
    return AuditContext(
        workdir=workdir,
        repository="owner/repo",
        branch="ai-factory/x",
        commit=str(implementation["data"]["commit"]),
        base_branch="main",
        pitch_event=pitch,
        implementation_event=implementation,
        implementation_count=count,
        prepare_receipt={"credential_scan": {"token_occurrences": 0}},
    )


class AuditTriggerAcceptanceTest(unittest.TestCase):
    def test_caused_implementation_completed_is_accepted_as_auditor_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, _pub = make_dispatcher(tmp, FakeRuntime([]))
            p = pitch_event()
            impl = implementation_event(3001, p)
            self.assertEqual(dispatcher.handle_event(impl), "accepted")
            self.assertEqual(dispatcher.handle_event(impl), "deduplicated")

    def test_caused_audit_completed_is_accepted_as_merger_trigger(self):
        # MP-16/17 integration change: audit.completed remains a caused fact,
        # but it is now the merger actor's trigger type — the merger reacts to
        # audit verdicts. It must therefore be accepted as new work even
        # though it is caused (the merger's own completion type is
        # merge.completed, so no self-loop exists).
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, _pub = make_dispatcher(tmp, FakeRuntime([]))
            p = pitch_event()
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            self.assertEqual(dispatcher.handle_event(audit), "accepted")
            self.assertEqual(dispatcher.handle_event(audit), "deduplicated")

    def test_caused_fixture_completion_type_does_not_retrigger_own_actor(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, _pub = make_dispatcher(tmp, FakeRuntime([]))
            trigger = construct_event(
                type="ai_factory.contract_fixture.recorded.v1",
                source="urn:ai-factory:producer:test",
                actor="urn:ai-factory:actor:test.operator",
                data={"note": "x"},
                id=fixed_uuid(4001),
                time="2026-01-02T03:04:05Z",
            )
            self.assertEqual(dispatcher.handle_event(trigger), "accepted")
            caused = dict(trigger)
            caused["id"] = fixed_uuid(4002)
            caused["causationid"] = trigger["id"]
            self.assertEqual(dispatcher.handle_event(caused), "caused-fact-ignored")



class MP18ReplayDedupTest(unittest.TestCase):
    """F3 regression: causal output dedup survives restart/group identity loss."""

    def test_completed_lifecycle_inputs_do_not_reprocess_with_empty_local_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event()
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            runtime = FakeRuntime([])
            dispatcher, _pub = make_dispatcher(tmp, runtime, scanned=[p, impl, audit])

            # Simulates a dispatcher restart with a different Kafka consumer
            # group: full bus replay, empty/unavailable local dedup memory.
            self.assertEqual(dispatcher.handle_event(p), "deduplicated")
            self.assertEqual(dispatcher.handle_event(impl), "deduplicated")
            self.assertNotIn(p["id"], dispatcher.store.records)
            self.assertNotIn(impl["id"], dispatcher.store.records)
            self.assertEqual(runtime.calls, [])

    def test_intervention_publication_is_idempotent_across_restart_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event()
            impl = implementation_event(3001, p)
            intervention = construct_event(
                type="ai_factory.human_intervention.requested.v1",
                source="urn:ai-factory:producer:actor-dispatcher",
                actor="urn:ai-factory:actor:dispatcher",
                caused_by=impl,
                subject=f"dispatcher-retry-exhaustion/{impl['id']}",
                data={
                    "summary": "Automated actor retries exhausted",
                    "context": "pre-existing intervention",
                    "options": ["approve re-dispatch of the original triggering event"],
                },
                id=fixed_uuid(3999),
                time="2026-01-02T03:04:09Z",
            )
            dispatcher, pub = make_dispatcher(tmp, FakeRuntime([]), scanned=[p, impl, intervention])
            self.assertEqual(dispatcher.handle_event(impl), "deduplicated")
            repeated = dispatcher.publish_escalation(impl, "exit-error: same failure", ["/tmp/log.json"])
            self.assertEqual(repeated["id"], intervention["id"])
            self.assertEqual(pub.published, [], "replay must not manufacture a second intervention fact")

    def test_intervention_subject_idempotence_is_chain_scoped_not_causation_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event()
            impl = implementation_event(3001, p)
            audit1 = audit_event(3002, impl, verdict="pass")
            audit2 = audit_event(3008, impl, verdict="pass")
            subject = f"merger-escalation/{impl['id']}"
            existing = construct_event(
                type="ai_factory.human_intervention.requested.v1",
                source="urn:ai-factory:producer:actor-runtime",
                actor="urn:ai-factory:actor:merger.devin",
                caused_by=audit1,
                subject=subject,
                data={"summary": "Merger risk arbitration escalates integration to a human", "context": "existing"},
                id=fixed_uuid(3998),
                time="2026-01-02T03:04:09Z",
            )
            dispatcher, pub = make_dispatcher(tmp, FakeRuntime([]), scanned=[p, impl, audit1, audit2, existing])
            duplicate_candidate = dict(existing)
            duplicate_candidate["id"] = fixed_uuid(3997)
            duplicate_candidate["causationid"] = audit2["id"]
            returned, metadata, created = dispatcher.publish_intervention_event_once(duplicate_candidate)
            self.assertFalse(created)
            self.assertIsNone(metadata)
            self.assertEqual(returned["id"], existing["id"])
            self.assertEqual(pub.published, [])



class MP18InterruptedRecordTest(unittest.TestCase):
    def test_running_record_reconciles_to_existing_completion_without_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event()
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            dispatcher, _pub = make_dispatcher(tmp, FakeRuntime([]), scanned=[p, impl, audit])
            record, _created = dispatcher.store.add_trigger(impl, now=100.0)
            dispatcher.store.update_record(impl["id"], status="running", attempts=1)
            dispatcher.reconcile_interrupted_records()
            record = dispatcher.store.records[impl["id"]]
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["completion_event_id"], audit["id"])

    def test_running_record_without_output_resumes_same_attempt_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event()
            impl = implementation_event(3001, p)
            dispatcher, _pub = make_dispatcher(tmp, FakeRuntime([]), scanned=[p, impl])
            record, _created = dispatcher.store.add_trigger(impl, now=100.0)
            dispatcher.store.update_record(impl["id"], status="running", attempts=2)
            dispatcher.reconcile_interrupted_records()
            record = dispatcher.store.records[impl["id"]]
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["attempts"], 2)
            self.assertIn("interrupted", record["last_failure"])

class AuditLifecycleTest(unittest.TestCase):
    def _run_audit_job(self, tmp, runtime, verdict_doc, verdict="pass", findings="f"):
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        impl = implementation_event(3001, p)
        workdir = Path(tmp) / "audit-wd"
        workdir.mkdir(parents=True, exist_ok=True)
        if verdict_doc is not None:
            (workdir / "verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
        context = fake_audit_context(workdir, impl, p)

        seed = [p, impl]

        def dynamic_scanner():
            docs = list(seed) + list(pub.published)
            return iter(docs)

        dispatcher._replay_scanner = dynamic_scanner
        return dispatcher, pub, p, impl, context, workdir

    def test_pass_verdict_emits_audit_completed_and_no_correction(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            commit = "ab" * 20
            verdict_doc = {"verdict": "pass", "findings": "all requirements met", "audited_commit": commit}
            dispatcher, pub, p, impl, context, workdir = self._run_audit_job(tmp, runtime, verdict_doc)
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(len(audits), 1)
            completion = audits[0]
            self.assertEqual(completion["causationid"], impl["id"])
            self.assertEqual(completion["data"]["verdict"], "pass")
            self.assertEqual(completion["data"]["commit"], commit)
            self.assertEqual(completion["data"]["findings"], "all requirements met")
            # pass requires no further action: no correction records, no escalations
            corrections = [r for r in dispatcher.store.records.values() if "correction" in r]
            self.assertEqual(corrections, [])
            escalations = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(escalations, [])

    def test_reject_verdict_creates_correction_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            commit = "ab" * 20
            verdict_doc = {"verdict": "reject", "findings": "hints do not persist", "audited_commit": commit}
            dispatcher, pub, p, impl, context, workdir = self._run_audit_job(tmp, runtime, verdict_doc)
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(len(audits), 1)
            audit_fact = audits[0]
            corrections = [r for r in dispatcher.store.records.values() if "correction" in r]
            self.assertEqual(len(corrections), 1)
            record = corrections[0]
            # keyed by the rejecting audit fact; triggering event is the original pitch
            self.assertEqual(record["event_id"], audit_fact["id"])
            self.assertEqual(record["triggering_event"]["id"], p["id"])
            self.assertEqual(record["status"], "scheduled")
            correction = record["correction"]
            self.assertEqual(correction["findings"], "hints do not persist")
            self.assertEqual(correction["branch"], "ai-factory/x")
            self.assertEqual(correction["cycle"], 1)
            self.assertEqual(correction["causation_event"]["id"], audit_fact["id"])
            # MP-29: every correction dispatch carries an explicit feedback
            # kind so retained state distinguishes semantic rejects from CI
            # failures and merge conflicts.
            self.assertEqual(correction["feedback_kind"], "audit-reject")

    def test_budget_exhaustion_escalates_exactly_once_with_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            commit = "ab" * 20
            verdict_doc = {"verdict": "reject", "findings": "still broken", "audited_commit": commit}
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="reject")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="reject")
            i3 = implementation_event(3005, a2)
            workdir = Path(tmp) / "audit-wd"
            workdir.mkdir(parents=True, exist_ok=True)
            (workdir / "verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
            context = fake_audit_context(workdir, i3, p, count=3)

            seed = [p, i1, a1, i2, a2, i3]

            def dynamic_scanner():
                docs = list(seed) + [e for e in pub.published if e not in seed]
                return iter(docs)

            dispatcher._replay_scanner = dynamic_scanner
            dispatcher.handle_event(i3)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            corrections = [r for r in dispatcher.store.records.values() if "correction" in r]
            self.assertEqual(corrections, [])
            escalations = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(escalations), 1)
            escalation = escalations[0]
            self.assertIn("budget", escalation["data"]["summary"].lower())
            self.assertIn("still broken", escalation["data"]["context"])
            self.assertIn("3 builder runs", escalation["data"]["context"])
            # escalation caused by the final audit fact
            latest_audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(escalation["causationid"], latest_audits[-1]["id"])

    def test_absent_verdict_is_non_delivery_without_emission(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub, p, impl, context, workdir = self._run_audit_job(tmp, runtime, None)
            # remove the verdict file the helper wrote
            verdict_path = workdir / "verdict.json"
            if verdict_path.exists():
                verdict_path.unlink()
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(audits, [])
            record = dispatcher.store.records[impl["id"]]
            self.assertIn("non-delivery", record["last_failure"])

    def test_causally_unbound_verdict_is_non_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "pass", "findings": "fine", "audited_commit": "0" * 40}
            dispatcher, pub, p, impl, context, workdir = self._run_audit_job(tmp, runtime, verdict_doc)
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(audits, [])
            record = dispatcher.store.records[impl["id"]]
            self.assertIn("causally bound", record["last_failure"])

    def test_broken_chain_fails_closed_before_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            impl = implementation_event(3001, pitch_event())
            # scanner sees ONLY the implementation event: pitch unreachable.
            dispatcher._replay_scanner = lambda: iter([impl])
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            self.assertEqual(runtime.calls, [])
            record = dispatcher.store.records[impl["id"]]
            self.assertIn("audit-input-unavailable", record["last_failure"])


class CorrectionExecutionTest(unittest.TestCase):
    def test_correction_record_dispatches_builder_with_correction_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="reject", findings="hints missing")
            correction = {
                "findings": "hints missing",
                "audit_event_id": a1["id"],
                "implementation_event_id": i1["id"],
                "branch": "ai-factory/x",
                "cycle": 1,
                "causation_event": a1,
            }
            record, created = dispatcher.store.add_correction_record(
                key_event_id=a1["id"],
                triggering_event=p,
                correction=correction,
                now=100.0,
            )
            self.assertTrue(created)
            from tests.test_dispatcher_git import fake_context, mediator_patch as git_mediator_patch

            context = fake_context(Path(tmp) / "wd")
            # simulate what prepare_delivery does in correction mode
            from ai_factory_runtime.delivery import build_prompt as _bp  # noqa: F401
            context.causation_event = a1
            receipt = {
                "repository": "owner/repo",
                "branch": "ai-factory/x",
                "head_sha": "abc123",
                "pull_request": {"pr_number": 7, "pr_url": "https://example.test/pr/7", "already_existed": True},
                "push": {"pushed": True},
                "diff_report": {"summary": {"commit_count": 2}},
                "credential_rescan": {"token_occurrences": 0},
            }

            def dynamic_scanner():
                return iter(pub.published)

            dispatcher._replay_scanner = dynamic_scanner
            with git_mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context) as prepare_mock, \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.finalize_delivery", return_value=receipt):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            # prepare_delivery received the correction context
            self.assertEqual(prepare_mock.call_count, 1)
            self.assertIsNotNone(prepare_mock.call_args.kwargs.get("correction"))
            completions = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"]
            self.assertEqual(len(completions), 1)
            # correction completion is caused by the rejecting audit fact
            self.assertEqual(completions[0]["causationid"], a1["id"])


if __name__ == "__main__":
    unittest.main()
