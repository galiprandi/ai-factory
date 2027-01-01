"""MP-29 offline tests: the merge-conflict correction loop on the same audited branch.

Covers the observable behavior cells the pitch requires, all offline:

(a) ``mergeable=false`` for the audited commit routes into Builder correction on
    the same branch instead of a merger retry;
(b) ``mergeable=null`` degrades to bounded re-verification (never merged, never
    corrected);
(c) a conflict-shaped merge refusal after a green/arbitrated path takes the
    same correction path, while a generic refusal does not;
(d) correction delivery after integrating a newer upstream base no longer
    misclassifies already-upstream commits as actor-authored new work, while
    actor commits and actor-introduced files remain fully policy-checked;
(e) the correction produces a new implementation completion for the new head
    commit in the same causal chain, and a corrected commit is never merged on
    the strength of the prior audit pass for a different commit;
(f) budget exhaustion produces exactly one intervention and no further
    automated corrections.

All git transport runs against local bare repositories; every GitHub API seam is
faked. No network access.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ai_factory_events import construct_event
from ai_factory_github import (
    AdapterError,
    MergeConflictError,
    PolicyViolationError,
    current_merge_base,
    inspect_diff,
)
from ai_factory_github.adapter import GitHubApi
from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.delivery import (
    DeliveryError,
    finalize_delivery,
    prepare_delivery,
)
from ai_factory_runtime.merger import (
    MERGEABILITY_ABSENT_PR,
    MERGEABILITY_CLEAN,
    MERGEABILITY_CONFLICT,
    MERGEABILITY_FOREIGN_HEAD,
    MERGEABILITY_UNKNOWN,
    build_merge_conflict_correction_prompt,
    classify_open_pr_mergeability,
    verify_pass_correlation,
)

from tests.test_dispatcher_audit import (
    FakeRuntime,
    audit_event,
    fixed_uuid,
    implementation_event,
    mediator_patch,
    pitch_event,
)
from tests.test_github_adapter import (
    RepoFixture,
    actor_commit,
    git,
    make_secret,
)
from tests.test_merger import COMMIT, fake_merger_context, green_report, make_dispatcher

# The exact refusal shape observed live in the MP-29 motivating incident
# (sudoku PR #37): HTTP 405 with a merge-conflict message body.
OBSERVED_405_REFUSAL = (
    "GitHub API PUT /repos/galiprandi/sudoku/pulls/37/merge returned HTTP 405: "
    '{"message": "Pull Request has merge conflicts", "documentation_url": '
    '"https://docs.github.com/rest/reference/pulls#merge-a-pull-request"}'
)


def make_conflict_pr_state(*, mergeable, head_sha=COMMIT, base_ref="main", number=37):
    """The adapter-NORMALIZED single-PR state the dispatcher consumes."""

    return {
        "number": number,
        "url": "https://example.test/pr/37",
        "state": "open",
        "merged": False,
        "merge_commit_sha": None,
        "head_sha": head_sha,
        "head_ref": "ai-factory/x",
        "base_ref": base_ref,
        "mergeable": mergeable,
    }


def raw_pr_document(*, mergeable, head_sha=COMMIT, base_ref="main", number=37):
    """The raw GitHub single-PR payload shape the adapter normalizes."""

    return {
        "number": number,
        "state": "open",
        "merged": False,
        "merge_commit_sha": None,
        "head": {"sha": head_sha, "ref": "ai-factory/x"},
        "base": {"ref": base_ref},
        "mergeable": mergeable,
        "html_url": "https://example.test/pr/37",
    }


class FakeApi:
    """Deterministic fake of the GitHub REST seam used by the adapter."""

    def __init__(self, pr_document=None, refusal=None):
        self.pr_document = pr_document if pr_document is not None else raw_pr_document(mergeable=True)
        self.refusal = refusal
        self.calls: list[tuple[str, str, object]] = []

    def request(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if path.endswith("/merge"):
            if self.refusal is not None:
                raise AdapterError(self.refusal)
            return 200, {"merged": True, "sha": "ef" * 20, "message": "merged"}
        if method == "GET" and "/pulls?" in path:
            return 200, [
                {"number": 37, "html_url": "https://example.test/pr/37", "head": {"sha": COMMIT}}
            ]
        if method == "GET" and path.rstrip("/").split("/")[-1].isdigit():
            return 200, self.pr_document
        return 200, {}


class MergePrConflictClassificationTest(unittest.TestCase):
    """The merge refusal is a conflict only with conflict-shaped evidence."""

    def test_observed_405_conflict_refusal_is_classified_as_conflict(self):
        secret = make_secret()
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi(refusal=OBSERVED_405_REFUSAL)
            with self.assertRaises(MergeConflictError) as raised:
                from ai_factory_github import merge_pr

                merge_pr(
                    repo="galiprandi/sudoku",
                    pr_number=37,
                    expected_head_sha=COMMIT,
                    secret=secret,
                    api=api,
                )
        evidence = raised.exception.evidence
        self.assertEqual(evidence["http_status"], 405)
        self.assertEqual(evidence["commit"], COMMIT)
        self.assertEqual(evidence["pr_number"], 37)
        self.assertIn("Pull Request has merge conflicts", evidence["detail"])

    def test_405_without_conflict_text_is_not_a_conflict(self):
        secret = make_secret()
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi(
                refusal=(
                    "GitHub API PUT /repos/o/r/pulls/37/merge returned HTTP 405: "
                    '{"message": "Method Not Allowed"}'
                )
            )
            from ai_factory_github import merge_pr

            with self.assertRaises(AdapterError) as raised:
                merge_pr(repo="o/r", pr_number=37, expected_head_sha=COMMIT, secret=secret, api=api)
            self.assertNotIsInstance(raised.exception, MergeConflictError)

    def test_server_error_is_never_a_conflict(self):
        secret = make_secret()
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi(
                refusal=(
                    "GitHub API PUT /repos/o/r/pulls/37/merge returned HTTP 500: "
                    '{"message": "Server Error"}'
                )
            )
            from ai_factory_github import merge_pr

            with self.assertRaises(AdapterError) as raised:
                merge_pr(repo="o/r", pr_number=37, expected_head_sha=COMMIT, secret=secret, api=api)
            self.assertNotIsInstance(raised.exception, MergeConflictError)

    def test_live_mergeable_false_for_pinned_head_is_conflict_before_put(self):
        secret = make_secret()
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi(pr_document=raw_pr_document(mergeable=False))
            from ai_factory_github import merge_pr

            with self.assertRaises(MergeConflictError) as raised:
                merge_pr(repo="o/r", pr_number=37, expected_head_sha=COMMIT, secret=secret, api=api)
        self.assertEqual(raised.exception.evidence["machine_mergeable"], False)
        self.assertEqual(
            [call for call in api.calls if call[0] == "PUT"],
            [],
            "no merge mutation may be attempted once the machine state reports a conflict",
        )

    def test_mergeable_none_proceeds_to_the_merge_attempt(self):
        """Unknown mergeability is not a conflict: the pinned merge is the re-verification."""

        secret = make_secret()
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi(pr_document=raw_pr_document(mergeable=None))
            from ai_factory_github import merge_pr

            merge = merge_pr(repo="o/r", pr_number=37, expected_head_sha=COMMIT, secret=secret, api=api)
        self.assertTrue(merge["merged"])
        self.assertEqual([call[0] for call in api.calls].count("PUT"), 1)


class ReadOpenPrStateTest(unittest.TestCase):
    def test_hydrates_machine_mergeability_for_the_open_pr(self):
        secret = make_secret()
        raw = raw_pr_document(mergeable=False)
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi(pr_document=raw)
            from ai_factory_github import read_open_pr_state

            state = read_open_pr_state(repo="o/r", branch="ai-factory/x", secret=secret, api=api)
        self.assertEqual(state["number"], 37)
        self.assertEqual(state["head_sha"], COMMIT)
        self.assertIs(state["mergeable"], False)
        self.assertEqual(state["base_ref"], "main")
        self.assertEqual(state["head_ref"], "ai-factory/x")

    def test_no_open_pr_is_none(self):
        secret = make_secret()
        with unittest.mock.patch.object(GitHubApi, "__init__", lambda self, s, api_base=None: None):
            api = FakeApi()
            api.request = unittest.mock.Mock(return_value=(200, []))
            from ai_factory_github import read_open_pr_state

            state = read_open_pr_state(repo="o/r", branch="ai-factory/x", secret=secret, api=api)
        self.assertIsNone(state)


class MergeabilityClassificationTest(unittest.TestCase):
    def test_machine_states_map_deterministically(self):
        self.assertEqual(
            classify_open_pr_mergeability(pr_state=make_conflict_pr_state(mergeable=True), expected_commit=COMMIT)[
                "mergeability"
            ],
            MERGEABILITY_CLEAN,
        )
        self.assertEqual(
            classify_open_pr_mergeability(pr_state=make_conflict_pr_state(mergeable=False), expected_commit=COMMIT)[
                "mergeability"
            ],
            MERGEABILITY_CONFLICT,
        )
        self.assertEqual(
            classify_open_pr_mergeability(pr_state=make_conflict_pr_state(mergeable=None), expected_commit=COMMIT)[
                "mergeability"
            ],
            MERGEABILITY_UNKNOWN,
        )
        self.assertEqual(
            classify_open_pr_mergeability(pr_state=None, expected_commit=COMMIT)["mergeability"],
            MERGEABILITY_ABSENT_PR,
        )

    def test_head_not_the_audited_commit_cannot_speak_for_it(self):
        classification = classify_open_pr_mergeability(
            pr_state=make_conflict_pr_state(mergeable=False, head_sha="cd" * 20),
            expected_commit=COMMIT,
        )
        self.assertEqual(classification["mergeability"], MERGEABILITY_FOREIGN_HEAD)
        self.assertEqual(classification["pr_head_sha"], "cd" * 20)

    def test_future_unknown_machine_value_is_ambiguity_never_clean(self):
        classification = classify_open_pr_mergeability(
            pr_state=make_conflict_pr_state(mergeable="maybe"),
            expected_commit=COMMIT,
        )
        self.assertEqual(classification["mergeability"], MERGEABILITY_UNKNOWN)

    def test_missing_audited_commit_fails_closed(self):
        from ai_factory_runtime.merger import MergerError

        with self.assertRaises(MergerError):
            classify_open_pr_mergeability(pr_state=make_conflict_pr_state(mergeable=True), expected_commit="")


class MergeConflictPromptTest(unittest.TestCase):
    def test_prompt_is_integration_specific_and_binding(self):
        prompt = build_merge_conflict_correction_prompt(
            pitch_text="# Approved pitch\n\nBuild the feature.",
            findings="machine evidence: mergeable=false",
            branch="ai-factory/x",
            base_branch="main",
            cycle=1,
        )
        self.assertIn("merge origin/main", prompt)
        self.assertIn("ai-factory/x", prompt)
        self.assertIn("NOT an audit rejection", prompt)
        self.assertIn("Do not attempt to push, fetch, pull", prompt)
        self.assertIn("do not rebase", prompt)
        self.assertIn("do not create a new branch", prompt)
        self.assertIn("preserved", prompt)

    def test_prompt_differs_from_ci_and_semantic_correction_prompts(self):
        from ai_factory_runtime.merger import build_ci_correction_prompt
        from ai_factory_runtime.audit import build_correction_prompt

        conflict = build_merge_conflict_correction_prompt(
            pitch_text="p", findings="f", branch="b", base_branch="main", cycle=1,
        )
        ci = build_ci_correction_prompt(pitch_text="p", failure_output="f", cycle=1)
        semantic = build_correction_prompt(pitch_text="p", findings="f", cycle=1)
        for other in (ci, semantic):
            self.assertNotEqual(conflict, other)
            self.assertNotIn("merge origin/main", other)


class MergerConflictLifecycleTest(unittest.TestCase):
    """Dispatcher-level choreography with all externals faked."""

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

    def _patches(self, context, *, check_state="pass", pr_state=None, merge_pr_side_effect=None, reconciliation=None):
        report = green_report(check_state)
        if check_state != "pass":
            report["signals"] = []
        # The mechanical reconciliation seam. Pre-reconciliation tests in this
        # module exercise the correction/escalation choreography, so the
        # default fixture is a CONFLICTED mechanical merge: the genuinely
        # semantic case that routes into the builder correction loop unchanged.
        if reconciliation is None:
            # MP-39 vocabulary: a conflicted mechanical merge is classified
            # semantic — the genuinely semantic case routing into the builder
            # correction loop unchanged.
            reconciliation = {
                "outcome": "semantic-conflict",
                "semantic_hunks": [
                    {
                        "path": "README.md",
                        "index": 0,
                        "reason": "fixture: same-region opposing edits",
                        "ours": ["delivery rewrite"],
                        "base": ["seed"],
                        "theirs": ["baseline rewrite"],
                    }
                ],
                "merge": {"detail": "fixture: mechanical merge conflicted"},
            }
        merge_kwargs = (
            {"side_effect": merge_pr_side_effect}
            if merge_pr_side_effect is not None
            else {
                "return_value": {
                    "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                    "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                }
            }
        )
        return [
            unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
            unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
            unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
            unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=report),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.read_open_pr_state",
                return_value=pr_state if pr_state is not None else make_conflict_pr_state(mergeable=True, number=7),
            ),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.find_open_pr",
                return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT},
            ),
            unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr", **merge_kwargs),
            unittest.mock.patch(
                "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                return_value=reconciliation,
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

    @staticmethod
    def _log_events(dispatcher):
        """The dispatcher log stream — the operator-facing observability surface."""

        return [json.loads(line) for line in dispatcher._output.getvalue().splitlines() if line.strip()]

    def test_mergeable_false_routes_to_conflict_correction_before_arbitration(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(outcome, "correction-dispatched")
            self.assertEqual(runtime.calls, [], "a conflicted branch never reaches the stochastic arbiter")
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [], "a conflicted branch is never merged")
            record = dispatcher.store.records[audit["id"]]
            correction = record["correction"]
            self.assertEqual(correction["feedback_kind"], "merge-conflict")
            self.assertEqual(correction["branch"], "ai-factory/x")
            self.assertEqual(correction["base_branch"], "main")
            self.assertEqual(correction["commit"], COMMIT)
            self.assertEqual(correction["audit_event_id"], audit["id"])
            self.assertEqual(correction["implementation_event_id"], impl["id"])
            self.assertEqual(correction["cycle"], 1)
            self.assertEqual(correction["causation_event"]["id"], audit["id"])
            self.assertIn("mergeable=false", correction["findings"])
            # the record transforms into the builder correction dispatch on the
            # same causal key, rooted back at the original pitch
            self.assertEqual(record["triggering_event"]["id"], p["id"])
            self.assertEqual(record["status"], "scheduled")
            # observability: the dispatcher log distinguishes the conflict
            # classification and its correction dispatch from CI correction and
            # semantic correction
            logs = self._log_events(dispatcher)
            events = [item["event"] for item in logs]
            self.assertIn("merger-mergeability-classified", events)
            self.assertIn("merger-merge-conflict-classified", events)
            self.assertIn("merger-conflict-correction-dispatch", events)
            self.assertIn("correction-dispatch-created", events)
            dispatch_log = next(item for item in logs if item["event"] == "correction-dispatch-created")
            self.assertEqual(dispatch_log["feedback_kind"], "merge-conflict")
            classified_log = next(item for item in logs if item["event"] == "merger-mergeability-classified")
            self.assertEqual(classified_log["mergeability"], MERGEABILITY_CONFLICT)
            self.assertNotIn("merger-ci-correction-dispatch", events)

    def test_mergeable_false_conflict_context_reaches_delivery_as_integration_prompt(self):
        """The correction produced by a classified conflict renders the integration prompt.

        The merger-side correction dispatch and the delivery-side prompt
        selection are two halves of one contract: ``feedback_kind ==
        "merge-conflict"`` must select the integration-specific prompt, never
        the CI or semantic correction prompts.
        """

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(outcome, "correction-dispatched")
            correction = dispatcher.store.records[audit["id"]]["correction"]
            self.assertEqual(correction["feedback_kind"], "merge-conflict")
            # the delivery side renders that exact correction context
            with tempfile.TemporaryDirectory() as delivery_tmp:
                _fixture, _tip, _upstream, delivery_context, _secret = prepare_merge_conflict_delivery(
                    Path(delivery_tmp)
                )
                self.assertIn("merge origin/main", delivery_context.prompt)
                self.assertIn("NOT an audit rejection", delivery_context.prompt)
                self.assertNotIn("repository validation", delivery_context.prompt)

    def test_mergeable_null_is_bounded_recheck_never_merge_never_correction(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            record_before = dict(dispatcher.store.records[audit["id"]])
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=None, number=7)),
            )
            self.assertEqual(outcome, "recheck-scheduled")
            self.assertEqual(runtime.calls, [], "unknown mergeability never fires the arbiter")
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["merger_rechecks"], 1)
            self.assertGreater(
                record["next_attempt_at"],
                record_before["next_attempt_at"],
                "the recheck is rescheduled with the bounded backoff",
            )
            # observability: pending recomputation is distinguished from
            # conflict correction and from check-state rechecks
            logs = self._log_events(dispatcher)
            recheck_log = next(item for item in logs if item["event"] == "merger-recheck-scheduled")
            self.assertEqual(recheck_log["reason"], "mergeability-pending-recomputation")
            classified_log = next(item for item in logs if item["event"] == "merger-mergeability-classified")
            self.assertEqual(classified_log["mergeability"], MERGEABILITY_UNKNOWN)
            events = [item["event"] for item in logs]
            self.assertNotIn("merger-conflict-correction-dispatch", events)
            self.assertNotIn("correction", record)
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [])
            interventions = [e for e in pub.published if "intervention" in e["type"]]
            self.assertEqual(interventions, [])

    def test_mergeability_recheck_is_bounded_and_then_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            from ai_factory_runtime.merger import MERGER_MAX_RECHECKS

            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            record = dispatcher.store.records[audit["id"]]
            record["merger_rechecks"] = MERGER_MAX_RECHECKS
            dispatcher.store.save()
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=None, number=7)),
            )
            self.assertEqual(outcome, "closed-unmerged")
            self.assertEqual(dispatcher.store.records[audit["id"]]["status"], "closed-unmerged")
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [])

    def test_conflict_shaped_merge_refusal_after_green_arbitration_routes_to_correction(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            evidence = {
                "repository": "owner/repo",
                "pr_number": 7,
                "branch": "ai-factory/x",
                "base_ref": "main",
                "commit": COMMIT,
                "http_status": 405,
                "machine_mergeable": None,
                "detail": OBSERVED_405_REFUSAL,
            }
            error = MergeConflictError(evidence)
            patches = self._patches(
                context,
                pr_state=make_conflict_pr_state(mergeable=True, number=7),
                merge_pr_side_effect=error,
            )
            outcome = self._run(dispatcher, patches)
            self.assertEqual(outcome, "correction-dispatched")
            self.assertEqual(len(runtime.calls), 1, "the arbiter did run before the refusal")
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [], "a conflict-refused merge is never published as merged")
            record = dispatcher.store.records[audit["id"]]
            correction = record["correction"]
            self.assertEqual(correction["feedback_kind"], "merge-conflict")
            self.assertIn("HTTP 405", correction["findings"])
            self.assertEqual(correction["conflict_evidence"]["source"], "merge-time-refusal")
            self.assertEqual(record["triggering_event"]["id"], p["id"])
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(record["attempts"], 0, "the correction dispatch starts a fresh attempt budget")

    def test_generic_merge_refusal_is_not_a_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            patches = self._patches(
                context,
                pr_state=make_conflict_pr_state(mergeable=True, number=7),
                merge_pr_side_effect=AdapterError("GitHub API PUT /x returned HTTP 500: Server Error"),
            )
            outcome = self._run(dispatcher, patches)
            self.assertEqual(outcome, "retry-scheduled", "a generic refusal keeps the existing failure machinery")
            record = dispatcher.store.records[audit["id"]]
            self.assertNotIn("correction", record)
            self.assertIn("merge-failed", record["last_failure"])

    def test_pr_state_read_failure_degrades_to_bounded_recheck_not_correction(self):
        """A conflict classification requires evidence; an unreadable state is not one."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            patches = self._patches(context)
            patches[4] = unittest.mock.patch(
                "ai_factory_runtime.dispatcher.read_open_pr_state",
                side_effect=AdapterError("GitHub API GET /repos/o/r/pulls?head=... network failure"),
            )
            outcome = self._run(dispatcher, patches)
            self.assertEqual(outcome, "recheck-scheduled")
            self.assertEqual(runtime.calls, [], "the arbiter never fires without a machine state read")
            record = dispatcher.store.records[audit["id"]]
            self.assertNotIn("correction", record)
            self.assertEqual(record["merger_rechecks"], 1)
            events = [item["event"] for item in self._log_events(dispatcher)]
            self.assertIn("merger-pr-state-read-transient-failure", events)
            self.assertNotIn("merger-conflict-correction-dispatch", events)
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [])

    def test_base_advancing_again_recurses_into_the_next_correction_cycle(self):
        """A second conflict after the first correction re-enters the same rules.

        The chain is pitch -> implementation1 -> audit1(pass) -> conflict ->
        implementation2 -> audit2(pass); the base branch advanced again while
        the correction was in flight, so the corrected commit is conflicted
        too. The shared budget still allows exactly one more correction cycle.
        """

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="pass")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="pass")
            chain = {"audit": a2, "impl": i2, "seed": [p, i1, a1, i2]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 2
            dispatcher.handle_event(a2)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(outcome, "correction-dispatched")
            correction = dispatcher.store.records[a2["id"]]["correction"]
            self.assertEqual(correction["feedback_kind"], "merge-conflict")
            self.assertEqual(correction["cycle"], 2, "the cycle reflects total builder runs in the chain")
            self.assertEqual(correction["audit_event_id"], a2["id"])
            self.assertEqual(correction["implementation_event_id"], i2["id"])
            self.assertEqual(correction["branch"], "ai-factory/x")
            self.assertEqual(dispatcher.store.records[a2["id"]]["triggering_event"]["id"], p["id"])
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [])

    def test_conflict_budget_exhaustion_escalates_exactly_once(self):
        """Merge-conflict-class budget: 4 correction cycles, then exactly one automatic
        re-dispatch; only exhaustion of the second chance escalates.

        This chain already carries the re-dispatch marker (the one automatic
        re-dispatch was consumed) and has reached 5 builder runs in a chain
        driven exclusively by mechanical merge-conflict feedback — no semantic
        reject anywhere. Both budgets are spent: escalation is terminal.
        """

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="pass")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="pass")
            i3 = implementation_event(3005, a2)
            a3 = audit_event(3006, i3, verdict="pass")
            i4 = implementation_event(3007, a3)
            a4 = audit_event(3008, i4, verdict="pass")
            i5 = implementation_event(3009, a4)
            a5 = audit_event(3010, i5, verdict="pass")
            # The one automatic re-dispatch this chain is entitled to has
            # already been consumed: a re-published pitch fact carrying the
            # additive redispatch marker for the original pitch id exists on
            # the bus.
            redispatch = dict(p)
            redispatch["id"] = fixed_uuid(3999)
            redispatch["causationid"] = p["id"]
            redispatch["data"] = dict(p["data"])
            redispatch["data"]["merge_conflict_redispatch_of"] = p["id"]
            chain = {"audit": a5, "impl": i5, "seed": [p, i1, a1, i2, a2, i3, a3, i4, a4, i5, redispatch]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 5
            dispatcher.handle_event(a5)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(outcome, "escalated")
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1, "exactly one intervention, no unbounded retries")
            self.assertIn("merge-conflict", interventions[0]["data"]["summary"].lower())
            self.assertIn("5 builder runs", interventions[0]["data"]["context"])
            self.assertIn("both budgets were spent", interventions[0]["data"]["context"].lower())
            self.assertEqual(interventions[0]["causationid"], a5["id"])
            record = dispatcher.store.records[a5["id"]]
            self.assertEqual(record["status"], "escalated")
            self.assertNotIn("correction", record, "no further automated correction beyond the merge-conflict budget")
            # A replayed duplicate audit pass must not manufacture a second escalation.
            pub.published.clear()
            dispatcher.handle_event(a5)
            self.assertEqual(
                [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"],
                [],
            )

    def test_merge_conflict_class_budget_allows_four_correction_cycles(self):
        """Separate budget accounting: a merge-conflict-driven chain is NOT exhausted
        at 3 builder runs — the merge-conflict class budgets 4 correction cycles."""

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
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(
                outcome,
                "correction-dispatched",
                "the merge-conflict-class budget is 4 correction cycles: 3 builder runs do not exhaust it",
            )
            correction = dispatcher.store.records[a3["id"]]["correction"]
            self.assertEqual(correction["feedback_kind"], "merge-conflict")
            self.assertEqual(correction["cycle"], 3)
            self.assertEqual(correction["correction_class"], "merge-conflict")
            self.assertEqual(correction["max_implementation_runs"], 5)

    def test_merge_conflict_budget_exhaustion_auto_redispatches_exactly_once(self):
        """When the merge-conflict-class correction budget is exhausted, the chain
        gets exactly one automatic re-dispatch of the original triggering event
        instead of an immediate human escalation."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            i1 = implementation_event(3001, p)
            a1 = audit_event(3002, i1, verdict="pass")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="pass")
            i3 = implementation_event(3005, a2)
            a3 = audit_event(3006, i3, verdict="pass")
            i4 = implementation_event(3007, a3)
            a4 = audit_event(3008, i4, verdict="pass")
            i5 = implementation_event(3009, a4)
            a5 = audit_event(3010, i5, verdict="pass")
            chain = {"audit": a5, "impl": i5, "seed": [p, i1, a1, i2, a2, i3, a3, i4, a4, i5]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 5
            dispatcher.handle_event(a5)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(outcome, "redispatched")
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(interventions, [], "exhaustion of the first budget never escalates directly")
            redispatches = [
                e
                for e in pub.published
                if e["type"] == "ai_factory.pitch.approved.v1"
                and e.get("data", {}).get("merge_conflict_redispatch_of") == p["id"]
            ]
            self.assertEqual(len(redispatches), 1, "exactly one automatic re-dispatch of the original trigger")
            redispatch = redispatches[0]
            self.assertNotEqual(redispatch["id"], p["id"], "the re-dispatch is a new additive fact, never a mutation")
            self.assertEqual(redispatch["causationid"], p["id"])
            self.assertEqual(redispatch["data"]["pitch_text"], p["data"]["pitch_text"])
            record = dispatcher.store.records[a5["id"]]
            self.assertEqual(record["status"], "redispatched")
            self.assertNotIn("correction", record)
            logs = self._log_events(dispatcher)
            events = [item["event"] for item in logs]
            self.assertIn("merger-conflict-auto-redispatch", events)
            self.assertIn("merger-conflict-auto-redispatch-published", events)

    def test_redispatch_budget_never_resets_across_generations(self):
        """The re-dispatched chain's pitch is the re-publication event itself; the
        redispatch counter must still see the consumed generation, so a second
        automatic re-dispatch is never published — escalation follows instead."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            # The re-published pitch fact of the FIRST automatic re-dispatch,
            # caused by the original pitch and carrying the root marker.
            redispatch = dict(p)
            redispatch["id"] = fixed_uuid(3900)
            redispatch["causationid"] = p["id"]
            redispatch["correlationid"] = p.get("correlationid", p["id"])
            redispatch["data"] = dict(p["data"])
            redispatch["data"]["merge_conflict_redispatch_of"] = p["id"]
            # The re-driven chain is rooted at the redispatch event and has
            # itself exhausted its merge-conflict-class correction budget.
            i1 = implementation_event(3001, redispatch)
            a1 = audit_event(3002, i1, verdict="pass")
            i2 = implementation_event(3003, a1)
            a2 = audit_event(3004, i2, verdict="pass")
            i3 = implementation_event(3005, a2)
            a3 = audit_event(3006, i3, verdict="pass")
            i4 = implementation_event(3007, a3)
            a4 = audit_event(3008, i4, verdict="pass")
            i5 = implementation_event(3009, a4)
            a5 = audit_event(3010, i5, verdict="pass")
            chain = {"audit": a5, "impl": i5, "seed": [p, redispatch, i1, a1, i2, a2, i3, a3, i4, a4, i5]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 5
            dispatcher.handle_event(a5)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(
                outcome,
                "escalated",
                "the second-chance generation is already spent: exhaustion escalates instead of re-dispatching again",
            )
            second_redispatches = [
                e
                for e in pub.published
                if e["type"] == "ai_factory.pitch.approved.v1"
                and e.get("data", {}).get("merge_conflict_redispatch_of")
            ]
            self.assertEqual(second_redispatches, [], "no further automatic re-dispatch beyond the first generation")
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1)
            self.assertIn("both budgets were spent", interventions[0]["data"]["context"].lower())

    def test_semantic_reject_chain_keeps_the_shared_budget(self):
        """A chain carrying a semantic audit reject keeps the shared 2-cycle budget:
        separate accounting means the merge-conflict extension never loosens
        semantic rejection budgets."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            p = pitch_event()
            i1 = implementation_event(3001, p)
            r1 = audit_event(3002, i1, verdict="reject")
            i2 = implementation_event(3003, r1)
            a2 = audit_event(3004, i2, verdict="pass")
            i3 = implementation_event(3005, a2)
            a3 = audit_event(3006, i3, verdict="pass")
            chain = {"audit": a3, "impl": i3, "seed": [p, i1, r1, i2, a2, i3]}
            dispatcher, pub, p2, impl, audit, context, workdir = self._setup(tmp, runtime, chain=chain)
            context.implementation_count = 3
            dispatcher.handle_event(a3)
            outcome = self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            self.assertEqual(
                outcome,
                "escalated",
                "the semantic-class chain is bounded to 2 correction cycles: 3 builder runs exhaust it",
            )
            interventions = [e for e in pub.published if e["type"] == "ai_factory.human_intervention.requested.v1"]
            self.assertEqual(len(interventions), 1)
            self.assertIn("3 builder runs", interventions[0]["data"]["context"])
            redispatches = [
                e
                for e in pub.published
                if e["type"] == "ai_factory.pitch.approved.v1"
                and e.get("data", {}).get("merge_conflict_redispatch_of") == p["id"]
            ]
            self.assertEqual(redispatches, [], "semantic chains never get the automatic re-dispatch")

    def test_conflict_dispatch_is_deduplicated_when_the_audit_pass_is_replayed(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            self._run(
                dispatcher,
                self._patches(context, pr_state=make_conflict_pr_state(mergeable=False, number=7)),
            )
            correction = dispatcher.store.records[audit["id"]]["correction"]
            # bus replay of the same audit pass: the record already exists, so
            # no second correction dispatch and no duplicate externally
            # visible effect is created.
            dispatcher.handle_event(audit)
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(record["correction"], correction)
            self.assertEqual(record["status"], "scheduled")
            self.assertEqual(len(dispatcher.store.records), 1)


class MechanicalReconciliationLifecycleTest(unittest.TestCase):
    """Merger-level choreography of the mechanical branch-aging reconciliation.

    The reconciliation seam is faked at the delivery-layer boundary; the
    behavior under test is the merger orchestration: when the mechanical
    merge applies cleanly and checks re-observed at the reconciled commit are
    green, the merger proceeds — the correction loop is never engaged, the
    builder never burns a model cycle.
    """

    def _setup(self, tmp, runtime, verdict_doc=None):
        dispatcher, pub = make_dispatcher(tmp, runtime)
        p = pitch_event()
        impl = implementation_event(3001, p)
        audit = audit_event(3002, impl, verdict="pass")
        seed = [p, impl]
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

    @staticmethod
    def _log_events(dispatcher):
        return [json.loads(line) for line in dispatcher._output.getvalue().splitlines() if line.strip()]

    def test_clean_mechanical_reconciliation_avoids_the_correction_loop_entirely(self):
        """mergeable=false + clean mechanical merge + green checks at the reconciled
        commit: no correction dispatch, no builder involvement, no escalation."""

        reconciled_head = "cd" * 20
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)
            report = green_report("pass")
            pr_states = [
                # first read: the audited commit is conflicted
                make_conflict_pr_state(mergeable=False, number=7),
                # re-read after reconciliation: the reconciled head is clean
                make_conflict_pr_state(mergeable=True, head_sha=reconciled_head, number=7),
            ]
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=report),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_open_pr_state", side_effect=pr_states),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": reconciled_head},
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.merge_pr",
                    return_value={
                        "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                        "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                    },
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    return_value={
                        "outcome": "reconciled",
                        "head_sha": reconciled_head,
                        "push": {"force": False},
                    },
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "succeeded", "the reconciled branch merges through the ordinary path")
            record = dispatcher.store.records[audit["id"]]
            self.assertNotIn("correction", record, "a clean mechanical merge never feeds the correction loop")
            self.assertEqual(record["status"], "succeeded")
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(len(merges), 1)
            # The completion fact keeps the audited commit as the causal commit
            # and carries the reconciled head as additive observability.
            self.assertEqual(merges[0]["data"]["commit"], COMMIT)
            self.assertEqual(merges[0]["data"]["merged_head_sha"], reconciled_head)
            self.assertTrue(merges[0]["data"]["mechanically_reconciled"])
            interventions = [e for e in pub.published if "intervention" in e["type"]]
            self.assertEqual(interventions, [])
            events = [item["event"] for item in self._log_events(dispatcher)]
            self.assertIn("merger-mechanical-reconciliation-applied", events)
            self.assertNotIn("merger-conflict-correction-dispatch", events)

    def test_conflicting_mechanical_merge_routes_to_correction_unchanged(self):
        """The genuinely semantic case: the mechanical merge conflicts, so the
        existing builder correction loop is engaged exactly as before."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.read_open_pr_state",
                    return_value=make_conflict_pr_state(mergeable=False, number=7),
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT},
                ),
                unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr"),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    return_value={
                        "outcome": "semantic-conflict",
                        "semantic_hunks": [
                            {
                                "path": "README.md",
                                "index": 0,
                                "reason": "conflict hunk has a non-empty base region",
                                "ours": ["delivery rewrite"],
                                "base": ["seed"],
                                "theirs": ["baseline rewrite"],
                            }
                        ],
                        "merge": {"detail": "CONFLICT (content): merge conflict in README.md"},
                    },
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "correction-dispatched")
            self.assertEqual(runtime.calls, [], "a conflicted branch never reaches the stochastic arbiter")
            correction = dispatcher.store.records[audit["id"]]["correction"]
            self.assertEqual(correction["feedback_kind"], "merge-conflict")
            events = [item["event"] for item in self._log_events(dispatcher)]
            self.assertIn("merger-mechanical-reconciliation-conflicted", events)
            self.assertIn("merger-conflict-correction-dispatch", events)

    def test_reconciliation_recheck_converges_on_the_reconciled_head(self):
        """End-to-end continuity: first pass reconciles but checks are pending at
        the new head (bounded recheck); the second pass restores the additive
        reconciliation state and merges the reconciled head — the foreign-head
        reclassification never strands the chain."""

        reconciled_head = "cd" * 20
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            verdict_doc = {"verdict": "auto-merge", "rationale": "small additive change", "commit": COMMIT}
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime, verdict_doc)
            dispatcher.handle_event(audit)

            def make_patches(check_state, pr_states, recon_return):
                def checks_for_commit(*, repo, commit, secret):
                    # Audited-commit checks are always green in this fixture;
                    # only the reconciled head's validation is inconclusive on
                    # the first pass, exactly like real CI right after a push.
                    state = "pass" if commit == COMMIT else check_state
                    return green_report(state)

                return [
                    unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                    unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                    unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                    unittest.mock.patch(
                        "ai_factory_runtime.dispatcher.read_check_states",
                        side_effect=checks_for_commit,
                    ),
                    unittest.mock.patch("ai_factory_runtime.dispatcher.read_open_pr_state", side_effect=pr_states),
                    unittest.mock.patch(
                        "ai_factory_runtime.dispatcher.find_open_pr",
                        return_value={"number": 7, "url": "https://x/7", "head_sha": reconciled_head},
                    ),
                    unittest.mock.patch(
                        "ai_factory_runtime.dispatcher.merge_pr",
                        return_value={
                            "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
                            "pr_url": "https://x/7", "branch": "ai-factory/x", "merge_method": "squash",
                        },
                    ),
                    unittest.mock.patch(
                        "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                        return_value=recon_return,
                    ),
                ]

            # First pass: conflicted, mechanical reconciliation applies cleanly,
            # but CI has not finished for the brand-new head — bounded recheck.
            patches = make_patches(
                "pending",
                [make_conflict_pr_state(mergeable=False, number=7)],
                {"outcome": "reconciled", "head_sha": reconciled_head, "branch": "ai-factory/x", "base_branch": "main"},
            )
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "recheck-scheduled")
            record = dispatcher.store.records[audit["id"]]
            self.assertEqual(
                record["mechanical_reconciliation"]["reconciled_head"],
                reconciled_head,
                "the additive dispatcher state carries the reconciliation continuity forward",
            )
            self.assertEqual(record["mechanical_reconciliation"]["audited_commit"], COMMIT)

            # Second pass: checks green; the merger must pin the merge at the
            # reconciled head — never re-strand on the foreign-head
            # reclassification against the audited commit.
            patches = make_patches(
                "pass",
                [make_conflict_pr_state(mergeable=True, head_sha=reconciled_head, number=7)],
                {"outcome": "already-current"},
            )
            # the execution-time machinery re-executes due records directly
            record["status"] = "scheduled"
            record["next_attempt_at"] = 0
            dispatcher.store.save()
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "succeeded")
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(len(merges), 1)
            self.assertEqual(merges[0]["data"]["commit"], COMMIT)
            self.assertEqual(merges[0]["data"]["merged_head_sha"], reconciled_head)

    def test_reconciliation_transport_failure_degrades_to_bounded_recheck(self):
        """Mechanical ambiguity is never a conflict and never a merge: bounded recheck."""

        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([])
            dispatcher, pub, p, impl, audit, context, workdir = self._setup(tmp, runtime)
            dispatcher.handle_event(audit)
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=context),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.read_open_pr_state",
                    return_value=make_conflict_pr_state(mergeable=False, number=7),
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": COMMIT},
                ),
                unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr"),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.attempt_mechanical_reconciliation",
                    side_effect=AdapterError("git fetch failed while refreshing remote refs (exit 128): network down"),
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertEqual(outcome, "recheck-scheduled")
            record = dispatcher.store.records[audit["id"]]
            self.assertNotIn("correction", record)
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [])
            events = [item["event"] for item in self._log_events(dispatcher)]
            self.assertIn("merger-mechanical-reconciliation-failed", events)


class CorrectedChainReAuditTest(unittest.TestCase):
    """A corrected commit is never merged on a prior audit pass for another commit."""

    def test_prior_audit_pass_never_merges_the_corrected_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            p = pitch_event()
            original = implementation_event(3001, p, commit="aa" * 20)
            original_audit = audit_event(3002, original, verdict="pass", commit="aa" * 20)
            corrected = implementation_event(3003, original_audit, commit="bb" * 20)
            corrected_audit = audit_event(3004, corrected, verdict="pass", commit="bb" * 20)
            seed = [p, original, original_audit, corrected, corrected_audit]
            workdir = Path(tmp) / "merger-wd"
            workdir.mkdir(parents=True, exist_ok=True)
            (workdir / "merge_verdict.json").write_text(
                json.dumps({"verdict": "auto-merge", "rationale": "r", "commit": "aa" * 20}),
                encoding="utf-8",
            )

            def dynamic_scanner():
                docs = list(seed) + [e for e in pub.published if e not in seed]
                return iter(docs)

            dispatcher._replay_scanner = dynamic_scanner

            # The stale audit pass certifies the ORIGINAL commit while the
            # live pull request head is the CORRECTED commit: the pinned merge
            # must refuse, and no merge.completed may exist for the old commit.
            dispatcher.handle_event(original_audit)
            patches = [
                unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
                unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", return_value=fake_merger_context(workdir, original, original_audit, p)),
                unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_merger_input"),
                unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green_report()),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.read_open_pr_state",
                    return_value=make_conflict_pr_state(mergeable=True, head_sha="bb" * 20),
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.find_open_pr",
                    return_value={"number": 7, "url": "https://x/7", "head_sha": "bb" * 20},
                ),
                unittest.mock.patch(
                    "ai_factory_runtime.dispatcher.merge_pr",
                    side_effect=AdapterError(
                        "PR #7 head bbbb does not match the verified commit aaaa; refusing to merge"
                    ),
                ),
            ]
            for patcher in patches:
                patcher.start()
            try:
                with mediator_patch():
                    outcome = dispatcher.process_one_due_job()
            finally:
                for patcher in patches:
                    patcher.stop()
            self.assertNotEqual(outcome, "succeeded")
            merges = [e for e in pub.published if e["type"].startswith("ai_factory.merge.completed")]
            self.assertEqual(merges, [], "the prior audit pass never merges the corrected commit")

    def test_stale_audit_commit_against_corrected_implementation_fails_correlation(self):
        p = pitch_event()
        original = implementation_event(3001, p, commit="aa" * 20)
        original_audit = audit_event(3002, original, verdict="pass", commit="aa" * 20)
        corrected = implementation_event(3003, original_audit, commit="bb" * 20)
        # An audit pass certifying the old commit while caused by the corrected
        # implementation is a stale-commit correlation defect: refused.
        with self.assertRaises(Exception):
            verify_pass_correlation(
                audit_event(3005, corrected, verdict="pass", commit="aa" * 20),
                [p, original, original_audit, corrected],
            )


def builder_actor():
    catalog = load_actor_catalog("contracts/actors/actor-catalog.v1.json")
    return catalog.actor_for_type("ai_factory.pitch.approved.v1")


_builder = builder_actor()
assert _builder is not None and _builder.git is not None
BUILDER_NAME = _builder.git.actor_name
BUILDER_EMAIL = _builder.git.actor_email

# The builder agent commits inside the prepared workdir where the actor
# identity is the repository-local git identity; the shared test helper
# injects a "seed" identity through the environment, so builder-work steps are
# issued with the actor identity explicitly.
BUILDER_GIT_ENV = {
    "GIT_AUTHOR_NAME": BUILDER_NAME,
    "GIT_AUTHOR_EMAIL": BUILDER_EMAIL,
    "GIT_COMMITTER_NAME": BUILDER_NAME,
    "GIT_COMMITTER_EMAIL": BUILDER_EMAIL,
    # the shared helper's global/system config suppression, without its
    # "seed" identity override
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def builder_git(args, cwd):
    """Run git as the builder actor identity (the in-workdir agent simulation)."""

    return git(args, cwd=cwd, extra_env=BUILDER_GIT_ENV, check=False)


def pitch_event_with_routing(repo: str, base_branch: str = "main", number: int = 4001) -> dict:
    text = (
        "---\n"
        f"target_repository: {repo}\n"
        f"base_branch: {base_branch}\n"
        "---\n\n# Test pitch\n\nBuild the thing.\n"
    )
    return construct_event(
        type="ai_factory.pitch.approved.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"title": "test pitch", "pitch_text": text},
        id=fixed_uuid(number),
        time="2026-01-02T03:04:05Z",
    )


def merge_conflict_correction(*, pitch: dict, audit: dict, branch: str, base_branch: str, commit: str, cycle: int = 1) -> dict:
    return {
        "findings": (
            "GitHub reports the delivery branch no longer integrates with the current base branch.\n"
            f"machine evidence: mergeable=false for commit {commit}"
        ),
        "feedback_kind": "merge-conflict",
        "audit_event_id": audit["id"],
        "implementation_event_id": audit["causationid"],
        "branch": branch,
        "base_branch": base_branch,
        "commit": commit,
        "cycle": cycle,
        "causation_event": audit,
    }


def seeded_conflicted_remote(root: Path, *, branch: str = "ai-factory/x"):
    """Build the exact MP-29 shape: an audited branch left behind by main.

    ``main`` carries a newer upstream commit authored by a non-actor identity
    that genuinely conflicts with the delivered branch's change, so the
    correction must perform a real integration. The delivered branch commits
    carry the builder actor identity, because that is the authorship the
    deterministic delivery policy expects.
    """

    fixture = RepoFixture(root)
    branch_work = root / "branch-work"
    git(["clone", str(fixture.bare), str(branch_work)])
    git(["checkout", "-b", branch], cwd=branch_work)
    actor_commit(
        branch_work,
        "feature.txt",
        "actor feature line\n",
        message="delivered audited work",
        name=BUILDER_NAME,
        email=BUILDER_EMAIL,
    )
    git(["push", "origin", branch], cwd=branch_work)
    branch_tip = git(["rev-parse", "HEAD"], cwd=branch_work).stdout.strip()

    upstream_work = root / "upstream-work"
    git(["clone", str(fixture.bare), str(upstream_work)])
    (upstream_work / "feature.txt").write_text("upstream baseline line\n", encoding="utf-8")
    git(["add", "feature.txt"], cwd=upstream_work)
    git(
        ["commit", "-m", "upstream baseline advance"],
        cwd=upstream_work,
        extra_env={
            "GIT_AUTHOR_NAME": "upstream.author",
            "GIT_AUTHOR_EMAIL": "upstream.author@example.test",
            "GIT_COMMITTER_NAME": "upstream.author",
            "GIT_COMMITTER_EMAIL": "upstream.author@example.test",
        },
    )
    git(["push", "origin", "main"], cwd=upstream_work)
    upstream_tip = git(["rev-parse", "HEAD"], cwd=upstream_work).stdout.strip()
    return fixture, branch_tip, upstream_tip


def fake_open_pr(calls):
    def _open(*, repo, branch, base, title, body, secret):
        calls.append({"repo": repo, "branch": branch, "base": base, "title": title})
        return {
            "created": False,
            "already_existed": True,
            "pr_number": 37,
            "pr_url": "https://example.test/pr/37",
            "branch": branch,
            "base": base,
        }

    return _open


def prepare_merge_conflict_delivery(root: Path, *, base_branch: str = "main"):
    """Prepare a merge-conflict correction delivery against the conflicted fixture.

    Returns ``(fixture, branch_tip, upstream_tip, delivery_context, secret)``.
    """

    fixture, branch_tip, upstream_tip = seeded_conflicted_remote(root)
    pitch = pitch_event_with_routing(str(fixture.bare), base_branch=base_branch)
    audit = audit_event(3002, implementation_event(3001, pitch), verdict="pass", commit=branch_tip)
    actor = builder_actor()
    assert actor is not None and actor.git is not None
    secret = make_secret()
    correction = merge_conflict_correction(
        pitch=pitch,
        audit=audit,
        branch="ai-factory/x",
        base_branch=base_branch,
        commit=branch_tip,
    )
    context = prepare_delivery(
        actor=actor,
        triggering_event=pitch,
        job_id="job-mp29",
        workdir_root=root / "workdirs",
        secret=secret,
        correction=correction,
    )
    return fixture, branch_tip, upstream_tip, context, secret


class CorrectionDeliveryDiffBaseTest(unittest.TestCase):
    """The upstream-integration diff-base defect, exercised against real git."""

    def _prepare(self, root: Path, *, base_branch: str = "main"):
        return prepare_merge_conflict_delivery(root, base_branch=base_branch)

    def test_upstream_commits_leave_the_actor_diff_range_after_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch_tip, upstream_tip, context, secret = self._prepare(root)
            self.assertEqual(context.pre_agent_head, branch_tip)
            self.assertEqual(context.diff_base_ref, "origin/main")
            # The pre-agent base is the stale merge-base: the defect anchor.
            self.assertEqual(context.base_sha, fixture.base_sha)

            # Simulate the builder: integrate the locally available current
            # base branch into the delivery branch and resolve coherently.
            merge = builder_git(["merge", "origin/main"], cwd=context.workdir)
            self.assertNotEqual(merge.returncode, 0, "the fixture must produce a real conflict")
            (context.workdir / "feature.txt").write_text(
                "actor feature line\nupstream baseline line\n", encoding="utf-8"
            )
            builder_git(["add", "feature.txt"], cwd=context.workdir)
            builder_git(["commit", "-m", "integrate current main into the delivery branch"], cwd=context.workdir)
            integration_head = git(["rev-parse", "HEAD"], cwd=context.workdir).stdout.strip()

            # Regression proof: against the STALE pre-agent base the upstream
            # commit is misclassified as actor-authored new work.
            stale_report = inspect_diff(
                workdir=context.workdir,
                base_sha=context.base_sha,
                actor_name=context.actor_name,
                actor_email=context.actor_email,
            )
            self.assertFalse(stale_report["policy"]["passed"])
            self.assertIn(
                "authorship_mismatch",
                {violation["rule"] for violation in stale_report["policy"]["violations"]},
            )
            self.assertIn(upstream_tip, {commit["sha"] for commit in stale_report["commits"]})

            # MP-29 behavior: finalization re-derives the diff base from the
            # current merge-base, so upstream commits leave the actor range.
            calls: list[dict] = []
            with unittest.mock.patch("ai_factory_runtime.delivery.open_pr", side_effect=fake_open_pr(calls)):
                receipt = finalize_delivery(context, secret=secret)
            self.assertTrue(receipt["push"]["policy_passed"])
            self.assertEqual(receipt["diff_base_refresh"]["final_base_sha"], upstream_tip)
            self.assertEqual(receipt["diff_base_refresh"]["pre_agent_base_sha"], fixture.base_sha)
            commits = receipt["diff_report"]["commits"]
            self.assertNotIn(upstream_tip, {commit["sha"] for commit in commits})
            self.assertTrue(commits, "the actor-introduced diff is still fully present")
            for commit in commits:
                self.assertEqual(commit["author_name"], context.actor_name)
                self.assertEqual(commit["author_email"], context.actor_email)
            self.assertEqual(receipt["head_sha"], integration_head)
            self.assertEqual(fixture.ref_sha("refs/heads/ai-factory/x"), integration_head)
            self.assertEqual(calls[0]["branch"], "ai-factory/x")
            self.assertEqual(calls[0]["base"], "main")

    def test_actor_introduced_denylisted_path_is_still_refused_after_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch_tip, upstream_tip, context, secret = self._prepare(root)
            # The actor's own delivered work touches a denylisted path; the
            # base refresh must not launder it out of the policy range.
            builder_git(["merge", "origin/main"], cwd=context.workdir)
            (context.workdir / "feature.txt").write_text(
                "actor feature line\nupstream baseline line\n", encoding="utf-8"
            )
            workflow = context.workdir / ".github/workflows/validate.yml"
            workflow.parent.mkdir(parents=True, exist_ok=True)
            workflow.write_text("name: x\n", encoding="utf-8")
            builder_git(["add", "."], cwd=context.workdir)
            builder_git(["commit", "-m", "integration with an actor-authored denylisted file"], cwd=context.workdir)
            with self.assertRaises(PolicyViolationError) as raised:
                finalize_delivery(context, secret=secret)
            self.assertIn(
                "denylist_path",
                {violation["rule"] for violation in raised.exception.report["policy"]["violations"]},
            )
            # the refused delivery pushed nothing: the remote branch is unchanged
            self.assertEqual(fixture.ref_sha("refs/heads/ai-factory/x"), branch_tip)

    def test_diff_base_ref_survives_the_checkpoint_roundtrip(self):
        """Recovery must resume the refreshed diff-base semantics, not the stale base."""

        with tempfile.TemporaryDirectory() as tmp:
            from ai_factory_runtime.delivery import (
                delivery_context_checkpoint,
                delivery_context_from_checkpoint,
            )

            root = Path(tmp)
            _fixture, _tip, _upstream, context, _secret = prepare_merge_conflict_delivery(root)
            document = delivery_context_checkpoint(context)
            recovered = delivery_context_from_checkpoint(json.loads(json.dumps(document)))
            self.assertEqual(recovered.diff_base_ref, "origin/main")
            self.assertEqual(recovered.pre_agent_head, context.pre_agent_head)
            self.assertEqual(recovered.base_sha, context.base_sha)

    def test_correction_without_upstream_integration_keeps_the_actor_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch_tip, upstream_tip, context, secret = self._prepare(root)
            # The builder fixes something without integrating main: the
            # merge-base is unchanged and delivery still succeeds.
            (context.workdir / "fix.txt").write_text("fix\n", encoding="utf-8")
            builder_git(["add", "fix.txt"], cwd=context.workdir)
            builder_git(["commit", "-m", "corrective fix without integration"], cwd=context.workdir)
            calls: list[dict] = []
            with unittest.mock.patch("ai_factory_runtime.delivery.open_pr", side_effect=fake_open_pr(calls)):
                receipt = finalize_delivery(context, secret=secret)
            self.assertEqual(receipt["diff_base_refresh"]["final_base_sha"], fixture.base_sha)
            self.assertEqual(receipt["diff_base_refresh"]["pre_agent_base_sha"], fixture.base_sha)
            self.assertTrue(receipt["push"]["policy_passed"])

    def test_undeterminable_merge_base_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch_tip, upstream_tip, context, secret = self._prepare(root, base_branch="trunk")
            # A declared base branch that does not exist in the clone cannot
            # yield a merge-base: delivery fails closed instead of guessing.
            self.assertEqual(context.base_sha, branch_tip)
            self.assertIsNone(current_merge_base(workdir=context.workdir, base_ref="origin/trunk"))
            (context.workdir / "fix.txt").write_text("fix\n", encoding="utf-8")
            builder_git(["add", "fix.txt"], cwd=context.workdir)
            builder_git(["commit", "-m", "work without a determinable base"], cwd=context.workdir)
            with self.assertRaisesRegex(DeliveryError, "cannot determine the current merge-base"):
                finalize_delivery(context, secret=secret)
            # fail-closed delivery pushed nothing
            self.assertEqual(fixture.ref_sha("refs/heads/ai-factory/x"), branch_tip)


class CorrectionExecutionCausalityTest(unittest.TestCase):
    """The correction dispatch produces a new implementation completion in the chain."""

    def test_merge_conflict_correction_record_dispatches_builder_and_emits_new_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture, branch_tip, upstream_tip = seeded_conflicted_remote(root)
            pitch = pitch_event_with_routing(str(fixture.bare))
            impl = implementation_event(3001, pitch, commit=branch_tip)
            audit = audit_event(3002, impl, verdict="pass", commit=branch_tip)
            runtime = FakeRuntime([("exited", 0)])
            dispatcher, pub = make_dispatcher(tmp, runtime)
            correction = merge_conflict_correction(
                pitch=pitch,
                audit=audit,
                branch="ai-factory/x",
                base_branch="main",
                commit=branch_tip,
            )
            record, created = dispatcher.store.add_correction_record(
                key_event_id=audit["id"],
                triggering_event=pitch,
                correction=correction,
                now=100.0,
            )
            self.assertTrue(created)

            # Simulate the builder's integration inside the prepared workdir,
            # then deliver mechanically: the completion must be a NEW
            # implementation.completed caused by the audit pass fact, carrying
            # the new head commit.
            actor = builder_actor()
            secret = make_secret()

            def dynamic_scanner():
                return iter([pitch, impl, audit] + [e for e in pub.published if e not in (pitch, impl, audit)])

            dispatcher._replay_scanner = dynamic_scanner

            from tests.test_dispatcher_git import mediator_patch as git_mediator_patch

            captured: dict = {}

            def fake_prepare(*, actor, triggering_event, job_id, workdir_root, secret, correction=None):
                context = prepare_delivery(
                    actor=actor,
                    triggering_event=triggering_event,
                    job_id=job_id,
                    workdir_root=workdir_root,
                    secret=secret,
                    correction=correction,
                )
                captured["context"] = context
                # the builder integrates the current base branch and resolves
                builder_git(["merge", "origin/main"], cwd=context.workdir)
                (context.workdir / "feature.txt").write_text(
                    "actor feature line\nupstream baseline line\n", encoding="utf-8"
                )
                builder_git(["add", "feature.txt"], cwd=context.workdir)
                builder_git(["commit", "-m", "integration correction"], cwd=context.workdir)
                return context

            with git_mediator_patch(), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=secret), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_delivery", side_effect=fake_prepare), \
                 unittest.mock.patch("ai_factory_runtime.dispatcher.cleanup_delivery"), \
                 unittest.mock.patch("ai_factory_runtime.delivery.open_pr", side_effect=fake_open_pr([])):
                outcome = dispatcher.process_one_due_job()
            self.assertEqual(outcome, "succeeded")
            completions = [
                event
                for event in pub.published
                if event["type"] in ("ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2")
            ]
            self.assertEqual(len(completions), 1)
            completion = completions[0]
            # causal chain: pitch -> implementation1 -> audit pass -> implementation2
            self.assertEqual(completion["causationid"], audit["id"])
            self.assertEqual(completion["data"]["branch"], "ai-factory/x")
            self.assertNotEqual(
                completion["data"]["commit"],
                branch_tip,
                "the correction produces a NEW head commit, not the audited one",
            )
            # the new head is what the next independent audit must certify
            self.assertEqual(
                completion["data"]["commit"],
                fixture.ref_sha("refs/heads/ai-factory/x"),
                "the delivered head is the integrated branch tip",
            )
            # the dispatch consumed the merge-conflict correction context and
            # delivered through the refreshed diff base
            self.assertEqual(record["correction"]["feedback_kind"], "merge-conflict")
            self.assertIn("merge origin/main", captured["context"].prompt)
            self.assertEqual(
                captured["context"].diff_base_ref,
                "origin/main",
            )


if __name__ == "__main__":
    unittest.main()
