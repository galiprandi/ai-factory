"""MP-XX lifecycle-registry pitch, phase 1: characterization tests.

These tests pin the CURRENT observable behavior of every dispatcher lifecycle
path (builder/git, audit, merger, gatekeeper) BEFORE any refactor begins:
given canned inputs, they assert the exact emitted facts, receipt shapes,
finalization behavior, and error mapping the unrefactored code produces.

They are the committed safety net for the extraction: they must pass against
the unrefactored code first and stay green at every extraction step. Any
breakage after an extraction means the extraction changed behavior — never
the characterization.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events import construct_event
from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.gatekeeper import VERDICT_FILENAME, GatekeeperContext
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_audit import (
    FakeMediator,
    FakePublisher,
    FakeRuntime,
    audit_event,
    fake_audit_context,
    fixed_uuid,
    implementation_event,
    mediator_patch,
    pitch_event,
)
from tests.test_dispatcher_git import fake_context
from tests.test_dispatcher_gatekeeper import submission_event
from tests.test_merger import fake_merger_context, green_report

COMMIT = "ab" * 20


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


def catalog():
    return load_actor_catalog()


class LifecycleDispatchResolutionCharacterizationTest(unittest.TestCase):
    """Pins which wrapper each catalog actor routes to inside
    ``_run_job_lifecycle`` and the exact precedence order of the markers."""

    def test_builder_actor_dispatches_through_git_wrapper(self):
        builder = catalog().actor_for_type("ai_factory.pitch.approved.v1")
        self.assertIsNotNone(builder)
        assert builder is not None
        self.assertIsNotNone(builder.git)
        self.assertIsNone(builder.audit)
        self.assertIsNone(builder.merger)
        self.assertIsNone(builder.gatekeeper)

    def test_auditor_actor_dispatches_through_audit_wrapper(self):
        auditor = catalog().actor_for_type("ai_factory.implementation.completed.v2")
        assert auditor is not None
        self.assertIsNotNone(auditor.audit)
        self.assertIsNone(auditor.git)
        self.assertIsNone(auditor.merger)
        self.assertIsNone(auditor.gatekeeper)

    def test_merger_actor_dispatches_through_merger_wrapper(self):
        merger = catalog().actor_for_type("ai_factory.audit.completed.v2")
        assert merger is not None
        self.assertIsNotNone(merger.merger)
        self.assertIsNone(merger.git)
        self.assertIsNone(merger.audit)
        self.assertIsNone(merger.gatekeeper)

    def test_gatekeeper_actor_dispatches_through_gatekeeper_wrapper(self):
        gatekeeper = catalog().actor_for_type("ai_factory.intake.submitted.v1")
        assert gatekeeper is not None
        self.assertIsNotNone(gatekeeper.gatekeeper)
        self.assertIsNone(gatekeeper.git)
        self.assertIsNone(gatekeeper.audit)
        self.assertIsNone(gatekeeper.merger)

    def test_fixture_echo_actor_has_no_lifecycle_marker_and_runs_plain(self):
        echo = catalog().actor_for_type("ai_factory.contract_fixture.recorded.v1")
        assert echo is not None
        self.assertIsNone(echo.git)
        self.assertIsNone(echo.audit)
        self.assertIsNone(echo.merger)
        self.assertIsNone(echo.gatekeeper)
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, _pub = make_dispatcher(tmp, runtime)
            result, receipt = dispatcher._run_job_lifecycle(
                echo,
                {
                    "id": fixed_uuid(4242),
                    "type": "ai_factory.contract_fixture.recorded.v1",
                    "data": {},
                },
                attempt=1,
            )
        # plain actors hit the bare runtime with no lifecycle wrapper and
        # produce no lifecycle receipt.
        self.assertIsNone(receipt)
        self.assertEqual(result.outcome, "exited")
        self.assertEqual(len(runtime.calls), 1)
        self.assertFalse(runtime.calls[0]["delivery"])

    def test_marker_precedence_merger_beats_audit_beats_gatekeeper_beats_git(self):
        """Resolution order merger/audit/gatekeeper/git is pinned.

        The production catalog never combines markers (the loader forbids
        it); this pins the resolution order on synthetic entries so any
        extraction regression in precedence is caught. Pre-extraction this
        order lived in the if/elif chain of ``_run_job_lifecycle``;
        post-extraction it lives in ``LEGACY_MARKER_LIFECYCLES`` resolution,
        with dispatch flowing through the registry either way — the
        observable precedence is unchanged, which is what this pins.
        """
        builder = catalog().actor_for_type("ai_factory.pitch.approved.v1")
        assert builder is not None
        from dataclasses import replace as dc_replace

        from ai_factory_runtime.catalog import AuditSpec, GatekeeperSpec, MergerSpec
        from ai_factory_runtime.lifecycle import LEGACY_MARKER_LIFECYCLES, lifecycle_name_for

        # exact precedence order of the legacy marker resolution
        self.assertEqual(
            LEGACY_MARKER_LIFECYCLES,
            (("merger", "merger"), ("audit", "audit"), ("gatekeeper", "gatekeeper"), ("git", "builder")),
        )

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, _pub = make_dispatcher(tmp, runtime)
            trigger = {"id": fixed_uuid(4243), "type": "x", "data": {}}

            calls = []

            def spy(name):
                def _impl(*args, **kwargs):
                    calls.append(name)
                    return JobResult(
                        job_id="spy", outcome="exited", exit_code=0, error=None,
                        log_path=Path(tmp) / "spy.json", started_at=0.0, finished_at=1.0,
                    ), None

                return _impl

            def registry_with_spies(names):
                import ai_factory_runtime.lifecycle as lifecycle_module

                original = dict(lifecycle_module.LIFECYCLE_HANDLERS)
                for name in names:
                    lifecycle_module.LIFECYCLE_HANDLERS[name] = spy(name)
                return original

            def restore(original):
                import ai_factory_runtime.lifecycle as lifecycle_module

                lifecycle_module.LIFECYCLE_HANDLERS.clear()
                lifecycle_module.LIFECYCLE_HANDLERS.update(original)

            combined = dc_replace(
                builder,
                merger=MergerSpec(),
                audit=AuditSpec(),
                gatekeeper=GatekeeperSpec(),
            )
            original = registry_with_spies(["merger", "audit", "gatekeeper", "builder"])
            try:
                dispatcher._run_job_lifecycle(combined, trigger, attempt=1)
            finally:
                restore(original)
            self.assertEqual(calls, ["merger"])
            self.assertEqual(lifecycle_name_for(combined), "merger")

            calls.clear()
            no_merger = dc_replace(builder, merger=None, audit=AuditSpec(), gatekeeper=GatekeeperSpec())
            original = registry_with_spies(["merger", "audit", "gatekeeper", "builder"])
            try:
                dispatcher._run_job_lifecycle(no_merger, trigger, attempt=1)
            finally:
                restore(original)
            self.assertEqual(calls, ["audit"])
            self.assertEqual(lifecycle_name_for(no_merger), "audit")

            calls.clear()
            gatekeeper_only = dc_replace(builder, merger=None, audit=None, gatekeeper=GatekeeperSpec())
            original = registry_with_spies(["merger", "audit", "gatekeeper", "builder"])
            try:
                dispatcher._run_job_lifecycle(gatekeeper_only, trigger, attempt=1)
            finally:
                restore(original)
            self.assertEqual(calls, ["gatekeeper"])
            self.assertEqual(lifecycle_name_for(gatekeeper_only), "gatekeeper")

            calls.clear()
            git_only = dc_replace(builder, merger=None, audit=None, gatekeeper=None)
            original = registry_with_spies(["merger", "audit", "gatekeeper", "builder"])
            try:
                dispatcher._run_job_lifecycle(git_only, trigger, attempt=1)
            finally:
                restore(original)
            self.assertEqual(calls, ["builder"])
            self.assertEqual(lifecycle_name_for(git_only), "builder")


class BuilderLifecycleCharacterizationTest(unittest.TestCase):
    """Pins the git-delivery lifecycle: routing parse -> prepare -> run ->
    finalize -> mechanical completion emission, plus failure mapping."""

    def _receipt(self) -> dict:
        return {
            "repository": "owner/repo",
            "branch": "ai-factory/x",
            "head_sha": "abc123",
            "pull_request": {"pr_number": 7, "pr_url": "https://example.test/pr/7", "already_existed": False},
            "push": {"pushed": True},
            "diff_report": {"summary": {"commit_count": 1}},
            "credential_rescan": {"token_occurrences": 0},
        }

    def test_verified_delivery_exact_completion_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            trigger = pitch_event()
            dispatcher.handle_event(trigger)
            context = fake_context(Path(tmp) / "wd")
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", return_value=context), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.finalize_delivery", return_value=self._receipt()):
                dispatcher._replay_scanner = lambda: iter(
                    type("Item", (), {"document": event})() for event in pub.published
                )
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            completions = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"]
            self.assertEqual(len(completions), 1)
            completion = completions[0]
            # exact causal binding and data shape pinned
            self.assertEqual(completion["causationid"], trigger["id"])
            self.assertEqual(completion["correlationid"], trigger["correlationid"])
            self.assertEqual(completion["data"]["outcome"], "completed")
            self.assertEqual(completion["data"]["repository"], "owner/repo")
            self.assertEqual(completion["data"]["branch"], "ai-factory/x")
            self.assertEqual(completion["data"]["commit"], "abc123")
            self.assertIn("https://example.test/pr/7", completion["data"]["summary"])
            record = dispatcher.store.records[trigger["id"]]
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["completion_event_id"], completion["id"])

    def test_secret_unavailable_is_secret_unavailable_outcome_before_any_work(self):
        from ai_factory_github import SecretUnavailableError

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            trigger = pitch_event()
            dispatcher.handle_event(trigger)
            with mediator_patch(), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.load_pat_secret",
                side_effect=SecretUnavailableError("no pat"),
            ):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            self.assertEqual(runtime.calls, [])
            record = dispatcher.store.records[trigger["id"]]
            self.assertIn("secret-unavailable", record["last_failure"])
            completions = [e for e in pub.published if e["type"] == "ai_factory.implementation.completed.v2"]
            self.assertEqual(completions, [])


class AuditLifecycleCharacterizationTest(unittest.TestCase):
    """Pins the audit lifecycle: pass verdict emission shape, reject
    correction dispatch, missing-artifact non-delivery error mapping."""

    def _run_audit(self, tmp, runtime, verdict_doc, seed_events=None):
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        impl = implementation_event(3001, p)
        workdir = Path(tmp) / "audit-wd"
        workdir.mkdir(parents=True, exist_ok=True)
        if verdict_doc is not None:
            (workdir / "verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
        context = fake_audit_context(workdir, impl, p)
        seed = list(seed_events) if seed_events is not None else [p, impl]

        def dynamic_scanner():
            docs = list(seed) + [e for e in pub.published if e not in seed]
            return iter(docs)

        dispatcher._replay_scanner = dynamic_scanner
        dispatcher.handle_event(impl)
        with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
             unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", return_value=context), \
             unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_audit_input"):
            outcome = dispatcher.process_one_due_job()
        return dispatcher, pub, p, impl, outcome

    def test_pass_verdict_exact_fact_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            commit = "ab" * 20
            verdict_doc = {"verdict": "pass", "findings": "all requirements met", "audited_commit": commit}
            dispatcher, pub, p, impl, outcome = self._run_audit(
                tmp, FakeRuntime([("exited", 0)]), verdict_doc
            )
            self.assertEqual(outcome, "succeeded")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(len(audits), 1)
            completion = audits[0]
            self.assertEqual(completion["causationid"], impl["id"])
            self.assertEqual(completion["data"]["verdict"], "pass")
            self.assertEqual(completion["data"]["commit"], commit)
            self.assertEqual(completion["data"]["findings"], "all requirements met")
            escalations = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(escalations, [])

    def test_reject_verdict_correction_record_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            commit = "ab" * 20
            verdict_doc = {"verdict": "reject", "findings": "hints do not persist", "audited_commit": commit}
            dispatcher, pub, p, impl, outcome = self._run_audit(
                tmp, FakeRuntime([("exited", 0)]), verdict_doc
            )
            self.assertEqual(outcome, "succeeded")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(len(audits), 1)
            corrections = [r for r in dispatcher.store.records.values() if "correction" in r]
            self.assertEqual(len(corrections), 1)
            correction = corrections[0]["correction"]
            self.assertEqual(correction["findings"], "hints do not persist")
            self.assertEqual(correction["branch"], "ai-factory/x")
            self.assertEqual(correction["cycle"], 1)
            self.assertEqual(correction["feedback_kind"], "audit-reject")

    def test_absent_verdict_artifact_maps_to_non_delivery_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            dispatcher, pub, p, impl, outcome = self._run_audit(
                tmp, FakeRuntime([("exited", 0)]), None
            )
            self.assertEqual(outcome, "retry-scheduled")
            audits = [e for e in pub.published if e["type"] == "ai_factory.audit.completed.v2"]
            self.assertEqual(audits, [])
            record = dispatcher.store.records[impl["id"]]
            self.assertIn("non-delivery", record["last_failure"])

    def test_broken_causal_chain_fails_closed_before_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            impl = implementation_event(3001, pitch_event())
            dispatcher._replay_scanner = lambda: iter([impl])
            dispatcher.handle_event(impl)
            with mediator_patch(), unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "retry-scheduled")
            self.assertEqual(runtime.calls, [])
            record = dispatcher.store.records[impl["id"]]
            self.assertIn("audit-input-unavailable", record["last_failure"])


class MergerLifecycleCharacterizationTest(unittest.TestCase):
    """Pins merger precondition and green-path behavior: reject audits never
    fire the agent; auto-merge verdicts emit exactly one merge.completed."""

    def test_audit_reject_closes_noop_without_agent_or_merge_fact(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="reject")
            dispatcher._replay_scanner = lambda: iter([p, impl, audit])
            dispatcher.handle_event(audit)
            outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "closed-noop")
            self.assertEqual(runtime.calls, [])
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "closed-noop")
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [])

    def test_green_auto_merge_exact_fact_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive UI change, low risk", "commit": COMMIT}
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            seed = [p, impl]
            workdir = Path(tmp) / "merger-wd"
            workdir.mkdir(parents=True, exist_ok=True)
            (workdir / "merge_verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
            context = fake_merger_context(workdir, impl, audit, p)

            def dynamic_scanner():
                docs = list(seed) + [e for e in pub.published if e not in seed]
                return iter(docs)

            dispatcher._replay_scanner = dynamic_scanner
            dispatcher.handle_event(audit)
            report = green_report("pass")
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=report),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_open_pr_state", return_value={
                    "number": 7, "url": "https://x/7", "head_sha": COMMIT, "head_ref": "ai-factory/x",
                    "base_ref": "main", "state": "open", "merged": False, "mergeable": True,
                }),
                unittest.mock.patch("ai_factory_runtime.dispatcher.find_open_pr",
                                    return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT}),
                unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr", return_value={
                    "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                    "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                }),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "succeeded")
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(len(merges), 1)
            merge = merges[0]
            self.assertEqual(merge["causationid"], audit["id"])
            self.assertEqual(merge["data"]["repository"], "owner/repo")
            self.assertEqual(merge["data"]["commit"], COMMIT)
            self.assertEqual(merge["data"]["merge_commit"], "ef" * 20)
            self.assertEqual(merge["data"]["pr_number"], 7)
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["completion_event_id"], merge["id"])


class GatekeeperLifecycleCharacterizationTest(unittest.TestCase):
    """Pins gatekeeper mechanical and semantic verdict behavior."""

    def _context(self, tmp: str, submission: dict, hard_failures: list[str]) -> GatekeeperContext:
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

    def test_mechanical_hard_failure_negative_verdict_without_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event("Modify existing missing/file.py.")
            context = self._context(tmp, submission, ["existing-reference-missing:missing/file.py"])
            runtime = unittest.mock.Mock()
            dispatcher, pub = make_dispatcher(tmp, runtime=runtime)
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), unittest.mock.patch(
                "ai_factory_runtime.dispatcher.prepare_gatekeeper_input", return_value=context
            ):
                result, receipt = dispatcher._run_gatekeeper_lifecycle(
                    load_actor_catalog().actor_for_type("ai_factory.intake.submitted.v1"),
                    submission,
                    attempt=1,
                )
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

    def test_semantic_buildable_verdict_acp_metadata_inlined_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            submission = submission_event()
            context = self._context(tmp, submission, [])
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
                result, receipt = dispatcher._run_gatekeeper_lifecycle(
                    load_actor_catalog().actor_for_type("ai_factory.intake.submitted.v1"),
                    submission,
                    attempt=1,
                )
            self.assertEqual(result.outcome, "exited")
            self.assertEqual(receipt["verdict"], "buildable")
            self.assertFalse(receipt["mechanical_only"])
            emitted = pub.published[0]
            self.assertEqual(emitted["data"]["verdict"], "buildable")
            self.assertEqual(emitted["data"]["acp_session_metadata"], metadata)


if __name__ == "__main__":
    unittest.main()
