"""Offline tests for the MP-11 CLI front.

Exercises the real CLI end-to-end against local bare remotes and a real
sops-encrypted fixture secret in /tmp (never ~/secrets). Asserts exit codes,
stderr diagnostics, and token redaction across every output path.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "github"))

import github_cli  # noqa: E402
from tests.test_github_adapter import GIT_ENV, RepoFixture, actor_commit  # noqa: E402
from tests.test_github_secrets import encrypt_fixture, sops_available  # noqa: E402

ACTOR_NAME = "fixture.actor"
ACTOR_EMAIL = "fixture.actor@ai-factory.local"
FAKE_TOKEN = "ghp_TESTFIXTURE0123456789abcdefghij"


def run_cli(argv):
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
        code = github_cli.main(argv)
    return code, stdout_buf.getvalue(), stderr_buf.getvalue()


@unittest.skipUnless(sops_available(), "sops or age key unavailable on this host")
class CliFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = RepoFixture(self.root)
        self.secret_file = encrypt_fixture(self.root, FAKE_TOKEN)
        if self.secret_file is None:
            self.skipTest("age public key derivation unavailable")

    def tearDown(self):
        self.tmp.cleanup()

    def cli_prepare(self, workdir=None):
        return run_cli([
            "prepare",
            "--repo", str(self.remote.bare),
            "--workdir", str(workdir or self.root / "work"),
            "--actor-name", ACTOR_NAME,
            "--actor-email", ACTOR_EMAIL,
            "--secret-path", str(self.secret_file),
        ])

    def test_prepare_happy_path_json_on_stdout(self):
        code, out, err = self.cli_prepare()
        self.assertEqual(code, 0, err)
        receipt = json.loads(out)
        self.assertEqual(receipt["credential_scan"]["token_occurrences"], 0)
        self.assertNotIn(FAKE_TOKEN, out)
        self.assertNotIn(FAKE_TOKEN, err)

    def test_missing_secret_exits_3_fail_closed(self):
        code, out, err = run_cli([
            "prepare",
            "--repo", str(self.remote.bare),
            "--workdir", str(self.root / "w2"),
            "--actor-name", ACTOR_NAME,
            "--actor-email", ACTOR_EMAIL,
            "--secret-path", str(self.root / "nonexistent-secret"),
        ])
        self.assertEqual(code, 3)
        self.assertIn("stderr", "stderr")  # trivial; real assertions below
        self.assertIn("SECRET UNAVAILABLE", err)
        self.assertEqual(out.strip(), "")

    def test_full_offline_flow_prepare_inspect_push(self):
        code, out, _ = self.cli_prepare()
        self.assertEqual(code, 0)
        receipt = json.loads(out)
        workdir = Path(receipt["workdir"])
        actor_commit(workdir, "src/app.py", "print('cli flow')\n")

        code, out, err = run_cli([
            "inspect",
            "--workdir", str(workdir),
            "--base-sha", receipt["base_sha"],
            "--actor-name", ACTOR_NAME,
            "--actor-email", ACTOR_EMAIL,
        ])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertTrue(report["policy"]["passed"])

        code, out, err = run_cli([
            "push",
            "--workdir", str(workdir),
            "--branch", "actor/cli-flow",
            "--base-sha", receipt["base_sha"],
            "--actor-name", ACTOR_NAME,
            "--actor-email", ACTOR_EMAIL,
            "--secret-path", str(self.secret_file),
        ])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["pushed"])
        self.assertEqual(
            self.remote.ref_sha("refs/heads/actor/cli-flow"), result["head_sha"]
        )

    def test_policy_violation_exits_2_machine_readable(self):
        code, out, _ = self.cli_prepare()
        receipt = json.loads(out)
        workdir = Path(receipt["workdir"])
        actor_commit(workdir, ".github/workflows/evil.yml", "on: push\n")
        code, out, err = run_cli([
            "push",
            "--workdir", str(workdir),
            "--branch", "actor/blocked",
            "--base-sha", receipt["base_sha"],
            "--actor-name", ACTOR_NAME,
            "--actor-email", ACTOR_EMAIL,
            "--secret-path", str(self.secret_file),
        ])
        self.assertEqual(code, 2)
        self.assertIn("push refused", err)
        payload = json.loads(out)
        self.assertFalse(payload["pushed"])
        self.assertIn("denylist_path", [v["rule"] for v in payload["policy"]["violations"]])
        self.assertIsNone(self.remote.ref_sha("refs/heads/actor/blocked"))

    def test_inspect_exit_2_on_violation(self):
        code, out, _ = self.cli_prepare()
        receipt = json.loads(out)
        # empty diff — no actor commits at all
        code, out, err = run_cli([
            "inspect",
            "--workdir", receipt["workdir"],
            "--base-sha", receipt["base_sha"],
            "--actor-name", ACTOR_NAME,
            "--actor-email", ACTOR_EMAIL,
        ])
        self.assertEqual(code, 2)
        report = json.loads(out)
        self.assertIn("empty_diff", [v["rule"] for v in report["policy"]["violations"]])

    def test_scan_command_zero_hits(self):
        code, out, _ = self.cli_prepare()
        receipt = json.loads(out)
        code, out, err = run_cli([
            "scan", "--workdir", receipt["workdir"], "--secret-path", str(self.secret_file),
        ])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["token_occurrences"], 0)

    def test_scan_command_detects_planted_token(self):
        code, out, _ = self.cli_prepare()
        receipt = json.loads(out)
        planted = Path(receipt["workdir"]) / "evil.txt"
        planted.write_text(f"leaked {FAKE_TOKEN}")
        code, out, err = run_cli([
            "scan", "--workdir", receipt["workdir"], "--secret-path", str(self.secret_file),
        ])
        self.assertEqual(code, 1)
        # The planted token must never appear in CLI output even as a scan hit.
        self.assertNotIn(FAKE_TOKEN, out)
        self.assertNotIn(FAKE_TOKEN, err)

    def test_no_token_in_any_output_across_flow(self):
        """Redaction sweep: run the full flow and grep all captured output."""
        captured = []
        code, out, err = self.cli_prepare()
        captured += [out, err]
        receipt = json.loads(out)
        workdir = Path(receipt["workdir"])
        actor_commit(workdir, "src/app.py", "print('x')\n")
        for argv in [
            ["inspect", "--workdir", str(workdir), "--base-sha", receipt["base_sha"],
             "--actor-name", ACTOR_NAME, "--actor-email", ACTOR_EMAIL],
            ["push", "--workdir", str(workdir), "--branch", "actor/redaction",
             "--base-sha", receipt["base_sha"], "--actor-name", ACTOR_NAME,
             "--actor-email", ACTOR_EMAIL, "--secret-path", str(self.secret_file)],
        ]:
            c, o, e = run_cli(argv)
            captured += [o, e]
        for blob in captured:
            self.assertNotIn(FAKE_TOKEN, blob)


class CliArgparseTest(unittest.TestCase):
    def test_unknown_command_nonzero(self):
        with self.assertRaises(SystemExit):
            with redirect_stderr(io.StringIO()):
                github_cli.build_parser().parse_args(["bogus"])


if __name__ == "__main__":
    unittest.main()
