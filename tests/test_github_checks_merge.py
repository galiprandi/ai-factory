"""Offline tests for the MP-16/17 adapter extensions.

Check-state consumption and merge execution, always against faked GitHubApi
seams — no network access anywhere in this module.
"""

from __future__ import annotations

import unittest

from ai_factory_github.adapter import (
    CHECK_STATE_FAIL,
    CHECK_STATE_MISSING,
    CHECK_STATE_PASS,
    CHECK_STATE_PENDING,
    CHECK_STATE_UNKNOWN,
    AdapterError,
    fetch_check_failure_output,
    get_pr,
    merge_pr,
    read_check_states,
)
from ai_factory_github.secrets import PatSecret

FAKE_TOKEN = "ghp_TESTFIXTURE0123456789abcdefghij"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def make_secret() -> PatSecret:
    return PatSecret(FAKE_TOKEN)


def check_run(name, status="completed", conclusion="success", run_id=1, output=None):
    run = {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "details_url": f"https://github.com/o/r/actions/runs/{run_id}",
    }
    if output is not None:
        run["output"] = output
    return run


class FakeChecksApi:
    """Test double keyed by request path for check/merge endpoints."""

    def __init__(self, *, check_runs=None, statuses=None, pr=None, merge_result=None,
                 check_run_details=None):
        self._check_runs = check_runs if check_runs is not None else []
        self._statuses = statuses if statuses is not None else []
        self._pr = pr
        self._merge_result = merge_result if merge_result is not None else {"merged": True, "sha": "feed" * 10}
        self._check_run_details = check_run_details or {}
        self._annotations = []
        self._job_log = ""
        self.requests = []

    def request(self, method, path, payload=None):
        self.requests.append((method, path, payload))
        if "/annotations" in path and method == "GET":
            return 200, self._annotations
        if "/check-runs/" in path and method == "GET":
            run_id = int(path.rsplit("/", 1)[1])
            return 200, self._check_run_details.get(run_id, {})
        if path.endswith("/check-runs") or "/check-runs?" in path:
            return 200, {"total_count": len(self._check_runs), "check_runs": self._check_runs}
        if path.endswith("/status"):
            return 200, {"state": "success" if self._statuses else "pending", "statuses": self._statuses}
        if "/pulls/" in path and path.endswith("/merge"):
            return 200, self._merge_result
        if "/pulls/" in path and method == "GET":
            return 200, self._pr or {}
        raise AssertionError(f"unexpected fake api request: {method} {path}")

    def request_text(self, method, path):
        self.requests.append((method, path, None))
        if "/actions/jobs/" in path:
            return self._job_log
        raise AssertionError(f"unexpected fake api text request: {method} {path}")


def pr_document(head_sha=COMMIT, state="open", merged=False):
    return {
        "number": 7,
        "state": state,
        "merged": merged,
        "head": {"sha": head_sha, "ref": "ai-factory/x"},
        "base": {"ref": "main"},
        "html_url": "https://github.com/o/r/pull/7",
    }


class ReadCheckStatesTest(unittest.TestCase):
    def read(self, api):
        return read_check_states(repo="o/r", commit=COMMIT, secret=make_secret(), api=api)

    def test_all_green_is_pass(self):
        api = FakeChecksApi(check_runs=[check_run("validate")])
        report = self.read(api)
        self.assertEqual(report["state"], CHECK_STATE_PASS)
        self.assertEqual(report["signal_count"], 1)

    def test_no_signals_is_missing_never_mergeable(self):
        api = FakeChecksApi(check_runs=[], statuses=[])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_MISSING)

    def test_failing_conclusion_is_fail(self):
        for conclusion in ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"):
            api = FakeChecksApi(check_runs=[check_run("validate", conclusion=conclusion)])
            self.assertEqual(self.read(api)["state"], CHECK_STATE_FAIL, conclusion)

    def test_in_progress_is_pending(self):
        api = FakeChecksApi(check_runs=[check_run("validate", status="in_progress", conclusion=None)])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_queued_is_pending(self):
        api = FakeChecksApi(check_runs=[check_run("validate", status="queued", conclusion=None)])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_neutral_conclusion_is_unknown_never_mergeable(self):
        api = FakeChecksApi(check_runs=[check_run("validate", conclusion="neutral")])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_UNKNOWN)

    def test_skipped_conclusion_is_unknown_never_mergeable(self):
        api = FakeChecksApi(check_runs=[check_run("validate", conclusion="skipped")])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_UNKNOWN)

    def test_unrecognized_future_conclusion_is_unknown(self):
        api = FakeChecksApi(check_runs=[check_run("validate", conclusion="whatever-next")])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_UNKNOWN)

    def test_mixed_pass_and_pending_is_pending(self):
        api = FakeChecksApi(check_runs=[
            check_run("a", conclusion="success", run_id=1),
            check_run("b", status="in_progress", conclusion=None, run_id=2),
        ])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_failure_dominates_pending(self):
        api = FakeChecksApi(check_runs=[
            check_run("a", conclusion="failure", run_id=1),
            check_run("b", status="in_progress", conclusion=None, run_id=2),
        ])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_FAIL)

    def test_legacy_status_failure_is_fail(self):
        api = FakeChecksApi(statuses=[{"context": "ci", "state": "failure", "id": 3}])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_FAIL)

    def test_legacy_status_pending_is_pending(self):
        api = FakeChecksApi(statuses=[{"context": "ci", "state": "pending", "id": 3}])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_legacy_status_success_combined_with_green_run_passes(self):
        api = FakeChecksApi(
            check_runs=[check_run("validate")],
            statuses=[{"context": "ci", "state": "success", "id": 3}],
        )
        report = self.read(api)
        self.assertEqual(report["state"], CHECK_STATE_PASS)
        self.assertEqual(report["signal_count"], 2)

    def test_malformed_check_runs_response_fails_closed(self):
        class Malformed(FakeChecksApi):
            def request(self, method, path, payload=None):
                if "/check-runs" in path:
                    return 200, ["not-a-dict"]
                return super().request(method, path, payload)

        with self.assertRaises(AdapterError):
            self.read(Malformed())

    def test_empty_commit_rejected(self):
        with self.assertRaises(AdapterError):
            read_check_states(repo="o/r", commit="", secret=make_secret(), api=FakeChecksApi())


class FetchFailureOutputTest(unittest.TestCase):
    def test_failure_output_composed_and_ordered(self):
        details = {
            1: {"output": {"title": "validate", "summary": "tests failed", "text": "line1\nline2"}},
        }
        api = FakeChecksApi(
            check_runs=[check_run("validate", conclusion="failure", run_id=1)],
            check_run_details=details,
        )
        text = fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api)
        self.assertIn("failing check_run: validate", text)
        self.assertIn("tests failed", text)
        self.assertIn("line1", text)

    def test_annotations_and_job_log_composed(self):
        details = {
            1: {"output": {}, "details_url": "https://github.com/o/r/actions/runs/9/job/42"},
        }
        api = FakeChecksApi(
            check_runs=[check_run("validate", conclusion="failure", run_id=1)],
            check_run_details=details,
        )
        api._annotations = [
            {"annotation_level": "warning", "message": "ignore me ordering", "path": ".github"},
            {"annotation_level": "failure", "message": "Process completed with exit code 1.", "path": ".github"},
        ]
        api._job_log = "line\nReferenceError: manifestSummaryy is not defined\n"
        text = fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api)
        self.assertIn("[failure]", text)
        self.assertIn("exit code 1", text)
        self.assertIn("job log tail:", text)
        self.assertIn("manifestSummaryy is not defined", text)
        self.assertLess(text.index("[failure]"), text.index("[warning]"))

    def test_no_failure_empty_output(self):
        api = FakeChecksApi(check_runs=[check_run("validate")])
        self.assertEqual(
            fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api), ""
        )

    def test_output_truncated_deterministically(self):
        details = {1: {"output": {"summary": "x" * 9000}}}
        api = FakeChecksApi(
            check_runs=[check_run("validate", conclusion="failure", run_id=1)],
            check_run_details=details,
        )
        text = fetch_check_failure_output(
            repo="o/r", commit=COMMIT, secret=make_secret(), api=api, max_chars=1000
        )
        self.assertLessEqual(len(text), 1100)
        self.assertIn("truncated deterministically", text)

    def test_token_redacted_in_output(self):
        details = {1: {"output": {"summary": f"leak {FAKE_TOKEN} end"}}}
        api = FakeChecksApi(
            check_runs=[check_run("validate", conclusion="failure", run_id=1)],
            check_run_details=details,
        )
        text = fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api)
        self.assertNotIn(FAKE_TOKEN, text)


class MergePrTest(unittest.TestCase):
    def test_happy_path_squash_merge(self):
        api = FakeChecksApi(pr=pr_document(), merge_result={"merged": True, "sha": "ab" * 20})
        result = merge_pr(
            repo="o/r", pr_number=7, expected_head_sha=COMMIT, secret=make_secret(), api=api
        )
        self.assertTrue(result["merged"])
        self.assertEqual(result["merge_commit"], "ab" * 20)
        self.assertEqual(result["merge_method"], "squash")
        merge_calls = [r for r in api.requests if r[0] == "PUT"]
        self.assertEqual(len(merge_calls), 1)
        self.assertEqual(merge_calls[0][2]["merge_method"], "squash")
        self.assertEqual(merge_calls[0][2]["sha"], COMMIT)

    def test_head_mismatch_refuses_before_merge(self):
        api = FakeChecksApi(pr=pr_document(head_sha="f" * 40))
        with self.assertRaises(AdapterError) as ctx:
            merge_pr(repo="o/r", pr_number=7, expected_head_sha=COMMIT, secret=make_secret(), api=api)
        self.assertIn("does not match", str(ctx.exception))
        self.assertFalse(any(r[0] == "PUT" for r in api.requests), "no merge attempt may happen")

    def test_closed_pr_refused(self):
        api = FakeChecksApi(pr=pr_document(state="closed"))
        with self.assertRaises(AdapterError):
            merge_pr(repo="o/r", pr_number=7, expected_head_sha=COMMIT, secret=make_secret(), api=api)

    def test_empty_expected_head_refused(self):
        api = FakeChecksApi(pr=pr_document())
        with self.assertRaises(AdapterError):
            merge_pr(repo="o/r", pr_number=7, expected_head_sha="", secret=make_secret(), api=api)

    def test_api_refusal_surfaces(self):
        api = FakeChecksApi(pr=pr_document(), merge_result={"merged": False, "message": "not mergeable"})
        with self.assertRaises(AdapterError) as ctx:
            merge_pr(repo="o/r", pr_number=7, expected_head_sha=COMMIT, secret=make_secret(), api=api)
        self.assertIn("refused", str(ctx.exception))

    def test_no_force_capability_in_merge_path(self):
        import inspect as inspect_module

        from ai_factory_github import adapter as adapter_module

        source = inspect_module.getsource(adapter_module.merge_pr)
        self.assertNotIn("--force", source)
        self.assertNotIn("force", source.lower().replace("force operations", ""))


class GetPrTest(unittest.TestCase):
    def test_pr_state_machine_readable(self):
        api = FakeChecksApi(pr=pr_document())
        pr = get_pr(repo="o/r", pr_number=7, secret=make_secret(), api=api)
        self.assertEqual(pr["head_sha"], COMMIT)
        self.assertEqual(pr["state"], "open")
        self.assertEqual(pr["base_ref"], "main")


if __name__ == "__main__":
    unittest.main()
