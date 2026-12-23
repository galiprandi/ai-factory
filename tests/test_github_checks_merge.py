"""Offline tests for the MP-16/17 + MP-18 adapter extensions.

Workflow-run check consumption and merge execution, always against faked
GitHubApi seams — no network access anywhere in this module.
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


def workflow_run(name, status="completed", conclusion="success", run_id=1, head_sha=COMMIT):
    return {
        "id": run_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "html_url": f"https://github.com/o/r/actions/runs/{run_id}",
        "head_sha": head_sha,
        "workflow_id": 77,
        "run_number": run_id,
        "event": "pull_request",
    }


class FakeChecksApi:
    """Test double keyed by request path for workflow-run/merge endpoints."""

    def __init__(self, *, workflow_runs=None, pr=None, merge_result=None, jobs=None):
        self._workflow_runs = workflow_runs if workflow_runs is not None else []
        self._pr = pr
        self._merge_result = merge_result if merge_result is not None else {"merged": True, "sha": "feed" * 10}
        self._jobs = jobs or {}
        self._job_logs = {}
        self.requests = []

    def request(self, method, path, payload=None):
        self.requests.append((method, path, payload))
        if "/actions/runs?" in path and method == "GET":
            return 200, {"total_count": len(self._workflow_runs), "workflow_runs": self._workflow_runs}
        if "/actions/runs/" in path and path.endswith("/jobs?per_page=100&page=1"):
            run_id = int(path.split("/actions/runs/", 1)[1].split("/", 1)[0])
            jobs = self._jobs.get(run_id, [])
            return 200, {"total_count": len(jobs), "jobs": jobs}
        if "/pulls/" in path and path.endswith("/merge"):
            return 200, self._merge_result
        if "/pulls/" in path and method == "GET":
            return 200, self._pr or {}
        raise AssertionError(f"unexpected fake api request: {method} {path}")

    def request_text(self, method, path):
        self.requests.append((method, path, None))
        if "/actions/jobs/" in path:
            job_id = int(path.split("/actions/jobs/", 1)[1].split("/", 1)[0])
            return self._job_logs.get(job_id, "")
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
        api = FakeChecksApi(workflow_runs=[workflow_run("validate")])
        report = self.read(api)
        self.assertEqual(report["state"], CHECK_STATE_PASS)
        self.assertEqual(report["signal_count"], 1)
        self.assertEqual(report["signals"][0]["kind"], "workflow_run")
        self.assertIn("/actions/runs?head_sha=", api.requests[0][1])
        self.assertFalse(any("/check-runs" in path or path.endswith("/status") for _m, path, _p in api.requests))

    def test_no_signals_is_missing_never_mergeable(self):
        api = FakeChecksApi(workflow_runs=[])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_MISSING)

    def test_failing_conclusion_is_fail(self):
        for conclusion in ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"):
            api = FakeChecksApi(workflow_runs=[workflow_run("validate", conclusion=conclusion)])
            self.assertEqual(self.read(api)["state"], CHECK_STATE_FAIL, conclusion)

    def test_in_progress_is_pending(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate", status="in_progress", conclusion=None)])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_queued_is_pending(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate", status="queued", conclusion=None)])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_neutral_conclusion_is_unknown_never_mergeable(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate", conclusion="neutral")])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_UNKNOWN)

    def test_skipped_conclusion_is_unknown_never_mergeable(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate", conclusion="skipped")])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_UNKNOWN)

    def test_unrecognized_future_conclusion_is_unknown(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate", conclusion="whatever-next")])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_UNKNOWN)

    def test_mixed_pass_and_pending_is_pending(self):
        api = FakeChecksApi(workflow_runs=[
            workflow_run("a", conclusion="success", run_id=1),
            workflow_run("b", status="in_progress", conclusion=None, run_id=2),
        ])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_PENDING)

    def test_failure_dominates_pending(self):
        api = FakeChecksApi(workflow_runs=[
            workflow_run("a", conclusion="failure", run_id=1),
            workflow_run("b", status="in_progress", conclusion=None, run_id=2),
        ])
        self.assertEqual(self.read(api)["state"], CHECK_STATE_FAIL)

    def test_wrong_head_sha_in_response_is_unknown_never_mergeable(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate", head_sha="f" * 40)])
        report = self.read(api)
        self.assertEqual(report["state"], CHECK_STATE_UNKNOWN)
        self.assertEqual(report["signals"][0]["classification"], CHECK_STATE_UNKNOWN)

    def test_malformed_workflow_runs_response_fails_closed(self):
        class Malformed(FakeChecksApi):
            def request(self, method, path, payload=None):
                if "/actions/runs?" in path:
                    return 200, ["not-a-dict"]
                return super().request(method, path, payload)

        with self.assertRaises(AdapterError):
            self.read(Malformed())

    def test_empty_commit_rejected(self):
        with self.assertRaises(AdapterError):
            read_check_states(repo="o/r", commit="", secret=make_secret(), api=FakeChecksApi())


class FetchFailureOutputTest(unittest.TestCase):
    def test_failure_output_composed_from_failed_job_logs(self):
        run = workflow_run("validate", conclusion="failure", run_id=9)
        api = FakeChecksApi(
            workflow_runs=[run],
            jobs={9: [{"id": 42, "name": "validate", "status": "completed", "conclusion": "failure"}]},
        )
        api._job_logs[42] = "line\nReferenceError: manifestSummaryy is not defined\n"
        text = fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api)
        self.assertIn("failing workflow_run: validate", text)
        self.assertIn("job: validate", text)
        self.assertIn("manifestSummaryy is not defined", text)
        self.assertFalse(any("/check-runs" in path or "/annotations" in path for _m, path, _p in api.requests))

    def test_multiple_failed_jobs_have_stable_order(self):
        run = workflow_run("validate", conclusion="failure", run_id=9)
        api = FakeChecksApi(
            workflow_runs=[run],
            jobs={9: [
                {"id": 43, "name": "z-job", "status": "completed", "conclusion": "failure"},
                {"id": 42, "name": "a-job", "status": "completed", "conclusion": "failure"},
            ]},
        )
        api._job_logs[42] = "aaa"
        api._job_logs[43] = "zzz"
        text = fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api)
        self.assertLess(text.index("a-job"), text.index("z-job"))

    def test_no_failure_empty_output(self):
        api = FakeChecksApi(workflow_runs=[workflow_run("validate")])
        self.assertEqual(
            fetch_check_failure_output(repo="o/r", commit=COMMIT, secret=make_secret(), api=api), ""
        )

    def test_output_truncated_deterministically(self):
        run = workflow_run("validate", conclusion="failure", run_id=9)
        api = FakeChecksApi(
            workflow_runs=[run],
            jobs={9: [{"id": 42, "name": "validate", "status": "completed", "conclusion": "failure"}]},
        )
        api._job_logs[42] = "x" * 9000
        text = fetch_check_failure_output(
            repo="o/r", commit=COMMIT, secret=make_secret(), api=api, max_chars=1000
        )
        self.assertLessEqual(len(text), 1100)
        self.assertIn("truncated deterministically", text)

    def test_token_redacted_in_output(self):
        run = workflow_run("validate", conclusion="failure", run_id=9)
        api = FakeChecksApi(
            workflow_runs=[run],
            jobs={9: [{"id": 42, "name": "validate", "status": "completed", "conclusion": "failure"}]},
        )
        api._job_logs[42] = f"leak {FAKE_TOKEN} end"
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


class MergeRecoveryTest(unittest.TestCase):
    def test_already_merged_exact_head_is_idempotent_recovery_without_second_put(self):
        document = pr_document(state="closed", merged=True)
        document["merge_commit_sha"] = "ab" * 20
        api = FakeChecksApi(pr=document)
        result = merge_pr(
            repo="o/r", pr_number=7, expected_head_sha=COMMIT, secret=make_secret(), api=api
        )
        self.assertTrue(result["merged"])
        self.assertTrue(result["already_merged"])
        self.assertEqual(result["merge_commit"], "ab" * 20)
        self.assertFalse(any(r[0] == "PUT" for r in api.requests), "terminal recovery must not mutate GitHub again")
