"""Offline tests for MP-21 audit-correction post-capture recovery.

The auditor and merger lifecycles must recover checkpoint-first when the
dispatcher dies after the ACP session result was captured but before
registration/publication: the captured verdict is reused, only mechanical
steps resume, and the stochastic agent is never re-executed. These tests
construct exactly the durable evidence a violent death would leave behind
(lifecycle checkpoint + runtime checkpoint with stop_reason + retained
workdir verdict artifact) and drive the real dispatcher recovery path.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_runtime.audit import audit_context_checkpoint
from ai_factory_runtime.merger import merger_context_checkpoint
from ai_factory_runtime.runtime import write_json_atomic

from tests.test_dispatcher_audit import (
    FakeRuntime,
    audit_event,
    fake_audit_context,
    implementation_event,
    make_dispatcher,
    mediator_patch,
    pitch_event,
)
from tests.test_merger import fake_merger_context, green_report

COMMIT = "ab" * 20


def seed_post_capture_death(job_log_root: Path, *, event_key: str, kind: str, context, workdir: Path) -> str:
    """Write exactly the durable evidence a post-capture dispatcher death leaves.

    The lifecycle checkpoint (written before the container run) plus the
    runtime checkpoint carrying the captured stop_reason, but NO final job
    log — the dispatcher died before the runtime result was registered.
    """

    job_log_root.mkdir(parents=True, exist_ok=True)
    job_id = f"{event_key}-attempt-1-deadbeef"
    if kind == "audit":
        session_context = audit_context_checkpoint(context)
    else:
        session_context = merger_context_checkpoint(context)
    write_json_atomic(
        job_log_root / f"{job_id}.lifecycle.json",
        {
            "schema_version": 1,
            "lifecycle_kind": kind,
            "job_id": job_id,
            "triggering_event_id": event_key,
            "attempt": 1,
            "session_context": session_context,
            "stage_history": [],
            "lifecycle_stage": f"{kind}-input-prepared",
            "updated_at_unix": 99.0,
        },
    )
    write_json_atomic(
        job_log_root / f"{job_id}.checkpoint.json",
        {
            "checkpoint_schema_version": 1,
            "job_id": job_id,
            "lifecycle_stage": "acp-session-result-retained",
            "checkpoint_updated_at_unix": 100.0,
            "started_at_unix": 90.0,
            "exit_code": -9,
            "protocol_result": {
                "protocol_version": 1,
                "session_id": "session-x",
                "stop_reason": "end_turn",
                "usage": {"inputTokens": 100, "outputTokens": 50},
            },
        },
    )
    return job_id


class AuditPostCaptureRecoveryTest(unittest.TestCase):
    def _setup(self, tmp, verdict_doc=None):
        runtime = FakeRuntime([])
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        impl = implementation_event(3001, p)
        workdir = Path(tmp) / "audit-wd"
        workdir.mkdir(parents=True, exist_ok=True)
        if verdict_doc is not None:
            (workdir / "verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
        context = fake_audit_context(workdir, impl, p)

        def dynamic_scanner():
            docs = [p, impl] + [e for e in pub.published if e not in (p, impl)]
            return iter(docs)

        dispatcher._replay_scanner = dynamic_scanner
        return dispatcher, pub, runtime, p, impl, context, workdir

    def test_post_capture_death_recovery_reuses_verdict_without_agent_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict_doc = {"verdict": "pass", "findings": "all requirements met", "audited_commit": COMMIT}
            dispatcher, pub, runtime, p, impl, context, workdir = self._setup(tmp, verdict_doc)
            job_id = seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(impl["id"]), kind="audit", context=context, workdir=workdir
            )
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input") as prepare, \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            self.assertEqual(runtime.calls, [], "the auditor agent must never be re-executed after capture")
            self.assertEqual(prepare.call_count, 0, "input acquisition must not re-run for captured work")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(len(audits), 1, "exactly one audit completion fact")
            self.assertEqual(audits[0]["data"]["verdict"], "pass")
            self.assertEqual(audits[0]["data"]["commit"], COMMIT)
            self.assertEqual(audits[0]["causationid"], impl["id"])
            # job identity continuity: the recovered job log carries the original job id
            recovered_log = Path(tmp) / "job-logs" / f"{job_id}.json"
            self.assertTrue(recovered_log.is_file(), "checkpoint must be promoted to the standard job log")
            promoted = json.loads(recovered_log.read_text(encoding="utf-8"))
            self.assertEqual(promoted["protocol_result"]["stop_reason"], "end_turn")
            receipt_path = Path(tmp) / "job-logs" / f"{job_id}.audit.json"
            self.assertTrue(receipt_path.is_file(), "audit receipt written under the recovered job identity")

    def test_recovery_rejected_without_captured_stop_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict_doc = {"verdict": "pass", "findings": "f", "audited_commit": COMMIT}
            dispatcher, pub, runtime, p, impl, context, workdir = self._setup(tmp, verdict_doc)
            job_id = seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(impl["id"]), kind="audit", context=context, workdir=workdir
            )
            # mid-session death: no stop_reason was ever captured
            checkpoint_path = Path(tmp) / "job-logs" / f"{job_id}.checkpoint.json"
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            checkpoint["protocol_result"] = {}
            checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")
            runtime.results.append(("exited", 0))
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            self.assertEqual(len(runtime.calls), 1, "incomplete sessions must retry the agent normally")

    def test_recovery_rejected_when_verdict_artifact_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, pub, runtime, p, impl, context, workdir = self._setup(tmp, verdict_doc=None)
            seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(impl["id"]), kind="audit", context=context, workdir=workdir
            )
            runtime.results.append(("exited", 0))
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(len(runtime.calls), 1, "no verdict artifact means no reusable completed work")
            self.assertEqual(outcome, "retry-scheduled", "the fresh run without a verdict is honest non-delivery")

    def test_recovery_rejected_when_workdir_destroyed(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict_doc = {"verdict": "pass", "findings": "f", "audited_commit": COMMIT}
            dispatcher, pub, runtime, p, impl, context, workdir = self._setup(tmp, verdict_doc)
            job_id = seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(impl["id"]), kind="audit", context=context, workdir=workdir
            )
            # point the checkpointed context at a destroyed workdir
            lifecycle_path = Path(tmp) / "job-logs" / f"{job_id}.lifecycle.json"
            lifecycle = json.loads(lifecycle_path.read_text(encoding="utf-8"))
            lifecycle["session_context"]["workdir"] = str(Path(tmp) / "gone")
            lifecycle_path.write_text(json.dumps(lifecycle), encoding="utf-8")
            runtime.results.append(("exited", 0))
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(len(runtime.calls), 1, "destroyed workdirs cannot recover; fresh execution required")


class MergerPostCaptureRecoveryTest(unittest.TestCase):
    def _setup(self, tmp, verdict_doc=None):
        runtime = FakeRuntime([])
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="pass")
        workdir = Path(tmp) / "merger-wd"
        workdir.mkdir(parents=True, exist_ok=True)
        if verdict_doc is not None:
            (workdir / "merge_verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
        context = fake_merger_context(workdir, impl, audit, p)

        def dynamic_scanner():
            seed = [p, impl]
            docs = seed + [e for e in pub.published if e not in seed]
            return iter(docs)

        dispatcher._replay_scanner = dynamic_scanner
        return dispatcher, pub, runtime, p, impl, audit, context, workdir

    def _adapter_patches(self):
        return [
            unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
            unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
            unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.read_open_pr_state",
                return_value={
                    "number": 7,
                    "url": "https://x/7",
                    "head_sha": COMMIT,
                    "head_ref": "ai-factory/x",
                    "base_ref": "main",
                    "state": "open",
                    "merged": False,
                    "mergeable": True,
                },
            ),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.find_open_pr",
                return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT},
            ),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.merge_pr",
                return_value={
                    "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                    "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                },
            ),
        ]

    def _run(self, dispatcher, patches):
        for patcher in patches:
            patcher.start()
        try:
            with mediator_patch():
                return dispatcher.process_one_due_job()
        finally:
            for patcher in patches:
                patcher.stop()

    def test_post_capture_recovery_auto_merge_without_agent_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict_doc = {"verdict": "auto-merge", "rationale": "trivial docs change", "commit": COMMIT}
            dispatcher, pub, runtime, p, impl, audit, context, workdir = self._setup(tmp, verdict_doc)
            job_id = seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(audit["id"]), kind="merger", context=context, workdir=workdir
            )
            prepare_patch = unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input")
            prepare = prepare_patch.start()
            try:
                dispatcher.handle_event(audit)
                outcome = self._run(dispatcher, self._adapter_patches())
            finally:
                prepare_patch.stop()
            self.assertEqual(outcome, "succeeded")
            self.assertEqual(runtime.calls, [], "the merger arbiter must never be re-executed after capture")
            self.assertEqual(prepare.call_count, 0)
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(len(merges), 1, "exactly one merge completion fact")
            self.assertEqual(merges[0]["data"]["commit"], COMMIT)
            self.assertEqual(merges[0]["data"]["merge_commit"], "ef" * 20)
            merge_window = Path(tmp) / "job-logs" / f"{job_id}.merge-window.json"
            self.assertTrue(merge_window.is_file(), "merge window evidence written under the recovered job identity")

    def test_post_capture_recovery_escalate_verdict_exactly_one_intervention(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict_doc = {"verdict": "escalate-human", "rationale": "touches auth core", "commit": COMMIT}
            dispatcher, pub, runtime, p, impl, audit, context, workdir = self._setup(tmp, verdict_doc)
            seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(audit["id"]), kind="merger", context=context, workdir=workdir
            )
            dispatcher.handle_event(audit)
            outcome = self._run(dispatcher, self._adapter_patches())
            self.assertEqual(outcome, "escalated")
            self.assertEqual(runtime.calls, [], "escalation recovery must not re-run the arbiter")
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1, "exactly one escalation intervention")
            self.assertIn("touches auth core", interventions[0]["data"]["context"])
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [])

    def test_merger_recovery_rejected_without_stop_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            verdict_doc = {"verdict": "auto-merge", "rationale": "r", "commit": COMMIT}
            dispatcher, pub, runtime, p, impl, audit, context, workdir = self._setup(tmp, verdict_doc)
            job_id = seed_post_capture_death(
                Path(tmp) / "job-logs", event_key=str(audit["id"]), kind="merger", context=context, workdir=workdir
            )
            checkpoint_path = Path(tmp) / "job-logs" / f"{job_id}.checkpoint.json"
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            checkpoint["protocol_result"] = {}
            checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")
            runtime.results.append(("exited", 0))
            patches = self._adapter_patches()
            patches.append(unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context))
            dispatcher.handle_event(audit)
            outcome = self._run(dispatcher, patches)
            self.assertEqual(len(runtime.calls), 1, "incomplete arbitration must retry the agent normally")


if __name__ == "__main__":
    unittest.main()
