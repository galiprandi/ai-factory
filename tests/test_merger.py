"""Offline tests for the MP-16/17 merger lifecycle machinery.

Covers verdict artifact validation, pass correlation preconditions, and the
dispatcher merger choreography: green-path arbitration, merge execution,
escalation, CI-fail correction dispatch with shared budget, and bounded
re-verification — all with faked adapter/runtime/bus seams, no network.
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
from ai_factory_runtime.merger import (
    MERGER_MAX_RECHECKS,
    MergerContext,
    validate_merge_verdict_artifact,
    verify_pass_correlation,
    MergerError,
)
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_audit import (
    FakeMediator,
    FakePublisher,
    FakeRuntime,
    audit_event,
    fixed_uuid,
    implementation_event,
    mediator_patch,
    pitch_event,
)

COMMIT = "ab" * 20


def green_report(state="pass"):
    return {
        "repository": "owner/repo",
        "commit": COMMIT,
        "state": state,
        "signal_count": 1,
        "signals": [
            {"kind": "workflow_run", "name": "validate", "status": "completed", "conclusion": "success", "classification": "pass"}
        ],
    }


def fake_merger_context(workdir: Path, impl: dict, audit: dict, pitch: dict, count: int = 1) -> MergerContext:
    return MergerContext(
        workdir=workdir,
        repository="owner/repo",
        branch="ai-factory/x",
        commit=str(impl["data"]["commit"]),
        base_branch="main",
        pitch_event=pitch,
        implementation_event=impl,
        audit_event=audit,
        implementation_count=count,
        check_report=green_report(),
        prepare_receipt={"credential_scan": {"token_occurrences": 0}},
    )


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


class MergeVerdictArtifactTest(unittest.TestCase):
    def test_valid_auto_merge(self):
        doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
        valid, reason = validate_merge_verdict_artifact(doc, expected_commit=COMMIT)
        self.assertTrue(valid, reason)

    def test_valid_escalate(self):
        doc = {"verdict": "escalate-human", "rationale": "touches auth", "commit": COMMIT}
        valid, _ = validate_merge_verdict_artifact(doc, expected_commit=COMMIT)
        self.assertTrue(valid)

    def test_rejects_unknown_fields(self):
        doc = {"verdict": "auto-merge", "rationale": "r", "commit": COMMIT, "extra": 1}
        valid, reason = validate_merge_verdict_artifact(doc, expected_commit=COMMIT)
        self.assertFalse(valid)
        self.assertIn("unknown fields", reason)

    def test_rejects_missing_fields(self):
        valid, reason = validate_merge_verdict_artifact({"verdict": "auto-merge"}, expected_commit=COMMIT)
        self.assertFalse(valid)
        self.assertIn("misses", reason)

    def test_rejects_invalid_verdict_enum(self):
        doc = {"verdict": "merge", "rationale": "r", "commit": COMMIT}
        valid, reason = validate_merge_verdict_artifact(doc, expected_commit=COMMIT)
        self.assertFalse(valid)
        self.assertIn("auto-merge", reason)

    def test_rejects_empty_rationale(self):
        doc = {"verdict": "auto-merge", "rationale": "  ", "commit": COMMIT}
        valid, reason = validate_merge_verdict_artifact(doc, expected_commit=COMMIT)
        self.assertFalse(valid)

    def test_rejects_commit_mismatch(self):
        doc = {"verdict": "auto-merge", "rationale": "r", "commit": "0" * 40}
        valid, reason = validate_merge_verdict_artifact(doc, expected_commit=COMMIT)
        self.assertFalse(valid)
        self.assertIn("causally bound", reason)


class PassCorrelationTest(unittest.TestCase):
    def test_happy_path_binds_same_commit_same_chain(self):
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="pass")
        result = verify_pass_correlation(audit, [p, impl, audit])
        self.assertEqual(result["commit"], COMMIT)
        self.assertEqual(result["implementation_event"]["id"], impl["id"])
        self.assertEqual(result["pitch_event"]["id"], p["id"])
        self.assertEqual(result["implementation_count"], 1)

    def test_reject_verdict_refused(self):
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="reject")
        with self.assertRaises(MergerError):
            verify_pass_correlation(audit, [p, impl, audit])

    def test_stale_commit_refused(self):
        p = pitch_event()
        impl = implementation_event(3001, p, commit="cd" * 20)
        audit = audit_event(3002, impl, verdict="pass", commit=COMMIT)
        with self.assertRaises(MergerError) as ctx:
            verify_pass_correlation(audit, [p, impl, audit])
        self.assertIn("stale-commit", str(ctx.exception))

    def test_missing_causation_target_fails_closed(self):
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="pass")
        with self.assertRaises(MergerError):
            verify_pass_correlation(audit, [p, audit])  # impl missing from replay

    def test_wrong_causation_type_refused(self):
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="pass")
        # corrupt: causation points at the pitch, not the implementation
        audit["causationid"] = p["id"]
        with self.assertRaises(MergerError) as ctx:
            verify_pass_correlation(audit, [p, impl, audit])
        self.assertIn("cross-chain", str(ctx.exception))

    def test_correction_chain_counts_shared_budget(self):
        p = pitch_event()
        i1 = implementation_event(3001, p)
        a1 = audit_event(3002, i1, verdict="pass")
        i2 = implementation_event(3003, a1)
        a2 = audit_event(3004, i2, verdict="pass")
        result = verify_pass_correlation(a2, [p, i1, a1, i2, a2])
        self.assertEqual(result["implementation_count"], 2)


class MergerLifecycleTest(unittest.TestCase):
    """Dispatcher-level merger choreography with all externals faked."""

    def _setup(self, tmp, runtime, verdict_doc=None, chain=None):
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        if chain is None:
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            seed = [p, impl]
        else:
            audit = chain["audit"]
            impl = chain["impl"]
            seed = chain["seed"]
        workdir = Path(tmp) / "merger-wd"
        workdir.mkdir(parents=True, exist_ok=True)
        if verdict_doc is not None:
            (workdir / "merge_verdict.json").write_text(json.dumps(verdict_doc), encoding="utf-8")
        context = fake_merger_context(workdir, impl, audit, p)

        def dynamic_scanner():
            docs = list(seed) + [e for e in pub.published if e not in seed]
            return iter(docs)

        dispatcher._replay_scanner = dynamic_scanner
        return dispatcher, pub, p, impl, audit, context, workdir

    def _patches(self, context, check_state="pass", merge_result=None, pr=None, pr_state=None,
                 merge_pr_side_effect=None):
        report = green_report(check_state)
        if check_state != "pass":
            report["signals"] = []
        return [
            unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
            unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
            unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
            unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=report),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.read_open_pr_state",
                return_value=pr_state
                if pr_state is not None
                else {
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
                return_value=pr if pr is not None else {"number": 7, "url": "https://x/7", "head_sha": COMMIT},
            ),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.merge_pr",
                **(
                    {"side_effect": merge_pr_side_effect}
                    if merge_pr_side_effect is not None
                    else {
                        "return_value": merge_result
                        or {
                            "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                            "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                        }
                    }
                ),
            ),
        ]

    def _run_with_patches(self, dispatcher, patches):
        for patcher in patches:
            patcher.start()
        try:
            with mediator_patch():
                return dispatcher.process_one_due_job()
        finally:
            for patcher in patches:
                patcher.stop()

    def test_audit_reject_never_fires_merger_agent(self):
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
            self.assertEqual(runtime.calls, [], "the merger agent must never run for rejects")
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "closed-noop")
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [])

    def test_green_path_auto_merge_emits_merge_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive UI change, low risk", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            outcome = self._run_with_patches(dispatcher, self._patches(context))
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

    def test_green_path_escalate_verdict_exactly_one_intervention_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "escalate-human", "rationale": "touches data deletion logic", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            outcome = self._run_with_patches(dispatcher, self._patches(context))
            self.assertEqual(outcome, "escalated")
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1, "exactly one escalation")
            self.assertIn("data deletion", interventions[0]["data"]["context"])
            self.assertEqual(interventions[0]["causationid"], audit["id"])
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [])
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "escalated")
            self.assertEqual(record["intervention_request_id"], interventions[0]["id"])

    def test_malformed_verdict_is_non_delivery_no_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "r", "commit": "0" * 40}  # unbound
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            outcome = self._run_with_patches(dispatcher, self._patches(context))
            self.assertEqual(outcome, "retry-scheduled")
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [])
            record = dispatcher.store.records[audit["id"]]
            self.assertIn("non-delivery", record["last_failure"])

    def test_pending_checks_reschedule_never_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            outcome = self._run_with_patches(dispatcher, self._patches(context, check_state="pending"))
            self.assertEqual(outcome, "recheck-scheduled")
            self.assertEqual(runtime.calls, [], "merger agent must never fire on pending checks")
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["merger_rechecks"], 1)
            self.assertGreater(record["next_attempt_at"], 100.0)

    def test_missing_checks_reschedule_then_terminal_after_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            record = dispatcher.store.records[audit["id"]]
            record["merger_rechecks"] = MERGER_MAX_RECHECKS
            dispatcher.store.save()
            outcome = self._run_with_patches(dispatcher, self._patches(context, check_state="missing"))
            self.assertEqual(outcome, "closed-unmerged")
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "closed-unmerged")

    def test_unknown_checks_never_mergeable(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            outcome = self._run_with_patches(dispatcher, self._patches(context, check_state="unknown"))
            self.assertEqual(outcome, "recheck-scheduled")
            self.assertEqual(runtime.calls, [])

    def test_failing_checks_dispatch_correction_shared_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            patches = self._patches(context, check_state="fail")
            patches.append(
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.fetch_check_failure_output",
                    return_value="--- failing check_run: validate ---\nassertion error line 3",
                )
            )
            outcome = self._run_with_patches(dispatcher, patches)
            self.assertEqual(outcome, "correction-dispatched")
            self.assertEqual(runtime.calls, [], "merger agent never fires on failing checks")
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "scheduled", "record transforms into correction dispatch")
            self.assertIn("correction", record)
            correction = record["correction"]
            self.assertEqual(correction["feedback_kind"], "ci-failure")
            self.assertIn("assertion error line 3", correction["findings"])
            self.assertEqual(correction["branch"], "ai-factory/x")
            self.assertEqual(correction["cycle"], 1)
            self.assertEqual(correction["causation_event"]["id"], audit["id"])
            # the record key stays the audit pass event id so the correction
            # completion causation scan matches the existing machinery
            self.assertEqual(record["event_id"], audit["id"])
            # the dispatch is now a builder job keyed to the original pitch
            self.assertEqual(record["triggering_event"]["id"], p["id"])

    def test_failing_checks_budget_exhausted_escalates_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="pass")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="pass")
            i3 = implementation_event(3005, a2)
            a3 = audit_event(3006, i3, verdict="pass")
            chain = {"audit": a3, "impl": i3, "seed": [p, i1, a1, i2, a2, i3]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 3
            dispatcher.handle_event(a3)
            patches = self._patches(context, check_state="fail")
            patches.append(
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.fetch_check_failure_output",
                    return_value="validation failed again",
                )
            )
            outcome = self._run_with_patches(dispatcher, patches)
            self.assertEqual(outcome, "escalated")
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1)
            self.assertIn("budget", interventions[0]["data"]["summary"].lower())
            self.assertIn("3 builder runs", interventions[0]["data"]["context"])
            record = dispatcher.store.records[a3["id"]]
            self.assertNotIn("correction", record, "no further correction dispatch beyond the shared budget")
            self.assertEqual(record["status"], "escalated")

    def test_shared_budget_counts_interleaved_semantic_and_mechanical_rejects(self):
        # chain: build -> audit reject -> correction build -> audit pass -> CI fail.
        # implementation_count is 2 at the CI failure, so exactly one correction
        # cycle remains in the shared budget regardless of feedback kind mixing.
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="reject")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="pass")
            chain = {"audit": a2, "impl": i2, "seed": [p, i1, a1, i2]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 2
            dispatcher.handle_event(a2)
            patches = self._patches(context, check_state="fail")
            patches.append(
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.fetch_check_failure_output",
                    return_value="ci failure output",
                )
            )
            outcome = self._run_with_patches(dispatcher, patches)
            self.assertEqual(outcome, "correction-dispatched", "one shared-budget cycle remains")
            correction = dispatcher.store.records[a2["id"]]["correction"]
            self.assertEqual(correction["cycle"], 2, "cycle count reflects total builder runs, not per-kind counts")


    def test_replayed_duplicate_audit_is_terminal_when_chain_already_merged(self):
        """MP-18/F3 regression: duplicate audit after merge never arbitrates/escalates."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            impl = implementation_event(3001, p)
            original_audit = audit_event(3002, impl, verdict="pass")
            merge = construct_event(
                type="ai_factory.merge.completed.v1",
                source="urn:ai-factory:producer:actor-runtime",
                actor="urn:ai-factory:actor:merger.devin",
                caused_by=original_audit,
                subject=f"merge/{original_audit['id']}",
                data={
                    "repository": "owner/repo",
                    "summary": "merged",
                    "branch": "ai-factory/x",
                    "merge_commit": "ef" * 20,
                    "commit": COMMIT,
                    "pr_number": 7,
                    "pr_url": "https://x/7",
                },
                id=fixed_uuid(3007),
                time="2026-01-02T03:04:08Z",
            )
            duplicate_audit = audit_event(3008, impl, verdict="pass")
            seed = [p, impl, original_audit, merge, duplicate_audit]
            dispatcher._replay_scanner = lambda: iter(seed)
            # MP-35 strengthens the MP-18 fold: transitive chain truth proves
            # the merge terminality at acceptance time already, so the
            # duplicate audit never even enters the retry store. The terminal
            # effects are identical — no arbitration, no checks read, no
            # duplicate publication — but the fold happens one step earlier.
            self.assertEqual(dispatcher.handle_event(duplicate_audit), "deduplicated-terminal-chain")
            read_checks = unittest.mock.Mock(side_effect=AssertionError("checks must not be read for integrated work"))
            with unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", read_checks):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "no-due-job")
            self.assertEqual(runtime.calls, [], "risk arbitration never fires for already-integrated work")
            self.assertEqual(pub.published, [], "no duplicate merge or escalation publication")

    def test_replayed_duplicate_audit_execution_path_still_folds_when_accepted_before_merge(self):
        """MP-18 execution-path regression: an audit accepted BEFORE the merge
        landed still folds to already-merged terminality when its merger
        evaluation runs after the merge completion is bus reality."""
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            impl = implementation_event(3001, p)
            original_audit = audit_event(3002, impl, verdict="pass")
            merge = construct_event(
                type="ai_factory.merge.completed.v1",
                source="urn:ai-factory:producer:actor-runtime",
                actor="urn:ai-factory:actor:merger.devin",
                caused_by=original_audit,
                subject=f"merge/{original_audit['id']}",
                data={
                    "repository": "owner/repo",
                    "summary": "merged",
                    "branch": "ai-factory/x",
                    "merge_commit": "ef" * 20,
                    "commit": COMMIT,
                    "pr_number": 7,
                    "pr_url": "https://x/7",
                },
                id=fixed_uuid(3007),
                time="2026-01-02T03:04:08Z",
            )
            duplicate_audit = audit_event(3008, impl, verdict="pass")
            # Accepted while the chain is not yet merged: the merge fact only
            # becomes bus reality afterwards (e.g. the original chain's merger
            # finished while this duplicate was still queued).
            dispatcher._replay_scanner = lambda: iter([p, impl, original_audit, duplicate_audit])
            self.assertEqual(dispatcher.handle_event(duplicate_audit), "accepted")
            merged_seed = [p, impl, original_audit, merge, duplicate_audit]
            dispatcher._replay_scanner = lambda: iter(merged_seed)
            dispatcher._caused_output_index = None
            dispatcher._causal_truth = None
            outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "folded-terminal-chain")
            self.assertEqual(runtime.calls, [], "risk arbitration never fires for already-integrated work")
            domain_publications = [event for event in pub.published if event["type"] != "ai_factory.liveness.heartbeat.v1"]
            self.assertEqual(domain_publications, [], "no duplicate merge or escalation publication")
            record = dispatcher.store.records[duplicate_audit["id"]]
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["completion_event_id"], merge["id"])
            self.assertTrue(record["already_integrated"])

    def test_merge_time_reverification_not_green_blocks_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "simple change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            # first read green (precondition), second read not green (merge-time re-verification)
            reports = [green_report("pass"), green_report("pending")]
            patches = self._patches(context)
            patches[3] = unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", side_effect=reports)
            outcome = self._run_with_patches(dispatcher, patches)
            self.assertEqual(outcome, "recheck-scheduled")
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [], "no merge when merge-time re-verification is not green")

    def test_merge_pr_head_mismatch_surfaces_as_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "simple change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            from ai_factory_github import AdapterError
            patches = self._patches(
                context,
                merge_pr_side_effect=AdapterError("head does not match the verified commit"),
            )
            outcome = self._run_with_patches(dispatcher, patches)
            self.assertEqual(outcome, "retry-scheduled")
            merges = [e for e in pub.published if e["type"] == "ai_factory.merge.completed.v2"]
            self.assertEqual(merges, [])

    def test_stale_commit_correlation_never_fires(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            impl = implementation_event(3001, p, commit="cd" * 20)
            audit = audit_event(3002, impl, verdict="pass", commit=COMMIT)
            dispatcher._replay_scanner = lambda: iter([p, impl, audit])
            dispatcher.handle_event(audit)
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
            ]
            outcome = self._run_with_patches(dispatcher, patches)
            self.assertEqual(outcome, "closed-noop")
            self.assertEqual(runtime.calls, [], "merger agent must never run on stale-commit correlation")


if __name__ == "__main__":
    unittest.main()
