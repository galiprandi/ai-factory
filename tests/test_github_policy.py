"""Offline tests for the MP-11 deterministic diff policy."""

from __future__ import annotations

import unittest

from ai_factory_github.policy import (
    DEFAULT_DENYLIST,
    evaluate_policy,
    is_denylisted,
    scan_added_lines,
)

ACTOR = {"name": "fixture.actor", "email": "fixture.actor@ai-factory.local"}


def commit(name=ACTOR["name"], email=ACTOR["email"], sha="a" * 40):
    return {"sha": sha, "author_name": name, "author_email": email}


class DenylistMatchTest(unittest.TestCase):
    def test_workflow_path_matches_minimum(self):
        self.assertIsNotNone(is_denylisted(".github/workflows/ci.yml", DEFAULT_DENYLIST))

    def test_nested_workflow_path_matches(self):
        self.assertIsNotNone(
            is_denylisted(".github/workflows/deep/nested.yml", DEFAULT_DENYLIST)
        )

    def test_similar_but_safe_path_does_not_match(self):
        self.assertIsNone(is_denylisted(".github/workflowsx/ci.yml", DEFAULT_DENYLIST))
        self.assertIsNone(is_denylisted("src/.github/workflows/ci.yml", DEFAULT_DENYLIST))
        self.assertIsNone(is_denylisted(".github/CODEOWNERS", DEFAULT_DENYLIST))

    def test_configurable_extra_entry(self):
        denylist = DEFAULT_DENYLIST + ["vendor/"]
        self.assertIsNotNone(is_denylisted("vendor/lib/x.py", denylist))

    def test_exact_file_entry(self):
        denylist = DEFAULT_DENYLIST + [".secrets"]
        self.assertIsNotNone(is_denylisted(".secrets", denylist))
        self.assertIsNone(is_denylisted(".secrets.bak", denylist))


class SecretPatternScanTest(unittest.TestCase):
    def scan_one(self, content: str):
        return scan_added_lines([("f.py", 1, content)])

    def test_github_classic_token_flagged(self):
        self.assertTrue(self.scan_one('token = "ghp_abcdefghijklmnopqrstuvwx"'))

    def test_github_fine_grained_pat_flagged(self):
        self.assertTrue(self.scan_one('t="github_pat_11AAAAAAAAAA0_abcdefghijklmnopqrst"'))

    def test_aws_key_flagged(self):
        self.assertTrue(self.scan_one("key = AKIAIOSFODNN7EXAMPLE"))

    def test_private_key_block_flagged(self):
        self.assertTrue(self.scan_one("-----BEGIN RSA PRIVATE KEY-----"))
        self.assertTrue(self.scan_one("-----BEGIN OPENSSH PRIVATE KEY-----"))

    def test_generic_secret_assignment_flagged(self):
        self.assertTrue(self.scan_one('password = "supersecretvalue123"'))
        self.assertTrue(self.scan_one("api_key: 'abcdefgh12345678'"))

    def test_clean_content_not_flagged(self):
        self.assertFalse(self.scan_one('greeting = "hello world"'))
        self.assertFalse(self.scan_one("def main():"))
        self.assertFalse(self.scan_one('password = ""'))
        self.assertFalse(self.scan_one("x = 42"))

    def test_finding_never_echoes_content(self):
        findings = self.scan_one('token = "ghp_abcdefghijklmnopqrstuvwx"')
        for finding in findings:
            self.assertNotIn("ghp_abcdefghijklmnopqrstuvwx", str(finding))
            self.assertIn("content_sha256_prefix", finding)


class EvaluatePolicyTest(unittest.TestCase):
    def evaluate(self, **overrides):
        params = {
            "commits": [commit()],
            "files": [{"path": "src/app.py", "additions": 3, "deletions": 0}],
            "added_lines": [("src/app.py", 1, "print('ok')")],
            "expected_author_name": ACTOR["name"],
            "expected_author_email": ACTOR["email"],
            "denylist": None,
        }
        params.update(overrides)
        return evaluate_policy(**params)

    def test_clean_diff_passes(self):
        result = self.evaluate()
        self.assertTrue(result["passed"])
        self.assertEqual(result["violations"], [])
        self.assertIn(".github/workflows/", result["denylist"])

    def test_workflow_touch_violation(self):
        result = self.evaluate(files=[{"path": ".github/workflows/ci.yml", "additions": 1, "deletions": 0}])
        self.assertFalse(result["passed"])
        rules = [v["rule"] for v in result["violations"]]
        self.assertIn("denylist_path", rules)

    def test_authorship_name_mismatch(self):
        result = self.evaluate(commits=[commit(name="evil.actor")])
        self.assertFalse(result["passed"])
        self.assertIn("authorship_mismatch", [v["rule"] for v in result["violations"]])

    def test_authorship_email_mismatch(self):
        result = self.evaluate(commits=[commit(email="evil@example.com")])
        self.assertFalse(result["passed"])

    def test_authorship_case_exactness(self):
        result = self.evaluate(commits=[commit(name=ACTOR["name"].upper())])
        self.assertFalse(result["passed"])

    def test_empty_diff_no_commits(self):
        result = self.evaluate(commits=[])
        self.assertFalse(result["passed"])
        self.assertIn("empty_diff", [v["rule"] for v in result["violations"]])

    def test_empty_diff_no_files(self):
        result = self.evaluate(files=[], added_lines=[])
        self.assertFalse(result["passed"])
        self.assertIn("empty_diff", [v["rule"] for v in result["violations"]])

    def test_secret_pattern_violation(self):
        result = self.evaluate(
            added_lines=[("src/app.py", 7, 'token = "ghp_abcdefghijklmnopqrstuvwx"')]
        )
        self.assertFalse(result["passed"])
        violations = [v for v in result["violations"] if v["rule"] == "secret_pattern"]
        self.assertTrue(violations)
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwx", str(violations))

    def test_minimum_denylist_cannot_be_dropped(self):
        result = self.evaluate(
            files=[{"path": ".github/workflows/evil.yml", "additions": 1, "deletions": 0}],
            denylist=["unrelated/"],
        )
        self.assertFalse(result["passed"])
        self.assertIn("denylist_path", [v["rule"] for v in result["violations"]])

    def test_multiple_violations_all_reported(self):
        result = self.evaluate(
            commits=[commit(name="evil"), commit(sha="b" * 40)],
            files=[{"path": ".github/workflows/x.yml", "additions": 1, "deletions": 0}],
            added_lines=[("x", 1, "-----BEGIN PRIVATE KEY-----")],
        )
        rules = [v["rule"] for v in result["violations"]]
        self.assertIn("authorship_mismatch", rules)
        self.assertIn("denylist_path", rules)
        self.assertIn("secret_pattern", rules)
        self.assertNotIn("empty_diff", rules)


if __name__ == "__main__":
    unittest.main()
