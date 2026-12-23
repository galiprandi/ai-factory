"""Offline tests for the MP-11 adapter operations.

All git transport happens against local bare repositories inside temporary
directories — no network. The GitHub API seam is always faked or mocked.
"""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

from ai_factory_github import adapter as adapter_module
from ai_factory_github.adapter import (
    EMPTY_TREE_SHA,
    AdapterError,
    GitHubApi,
    PolicyViolationError,
    canonical_repo_url,
    inspect_diff,
    open_pr,
    prepare_workdir,
    push_branch,
    scan_workdir_for_credentials,
)
from ai_factory_github.secrets import PatSecret

ACTOR_NAME = "fixture.actor"
ACTOR_EMAIL = "fixture.actor@ai-factory.local"
FAKE_TOKEN = "ghp_TESTFIXTURE0123456789abcdefghij"

GIT_ENV = {
    "GIT_AUTHOR_NAME": "seed",
    "GIT_AUTHOR_EMAIL": "seed@example.com",
    "GIT_COMMITTER_NAME": "seed",
    "GIT_COMMITTER_EMAIL": "seed@example.com",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}


def git(args, cwd=None, extra_env=None, check=True):
    env = dict(os.environ)
    env.update(GIT_ENV)
    if extra_env:
        env.update(extra_env)
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {args} failed: {result.stderr}")
    return result


def make_secret() -> PatSecret:
    return PatSecret(FAKE_TOKEN)


class RepoFixture:
    """A local bare repo acting as the remote, optionally seeded with a commit."""

    def __init__(self, root: Path, name: str = "remote.git", seed: bool = True) -> None:
        self.bare = root / name
        git(["init", "--bare", "-b", "main", str(self.bare)])
        self.base_sha: str | None = None
        if seed:
            seed_dir = root / "seed-work"
            git(["clone", str(self.bare), str(seed_dir)])
            (seed_dir / "README.md").write_text("seed\n")
            git(["add", "README.md"], cwd=seed_dir)
            git(["commit", "-m", "seed commit"], cwd=seed_dir)
            git(["push", "origin", "main"], cwd=seed_dir)
            self.base_sha = git(["rev-parse", "HEAD"], cwd=seed_dir).stdout.strip()

    def ref_sha(self, ref: str) -> str | None:
        result = git(["rev-parse", "--verify", ref], cwd=self.bare, check=False)
        if result.returncode != 0:
            return None
        return result.stdout.strip()


def actor_commit(workdir: Path, filename: str, content: str, message="actor work",
                 name=None, email=None):
    target = workdir / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    effective_name = name or ACTOR_NAME
    effective_email = email or ACTOR_EMAIL
    env = {
        "GIT_AUTHOR_NAME": effective_name,
        "GIT_COMMITTER_NAME": effective_name,
        "GIT_AUTHOR_EMAIL": effective_email,
        "GIT_COMMITTER_EMAIL": effective_email,
    }
    git(["add", filename], cwd=workdir)
    git(["commit", "-m", message], cwd=workdir, extra_env=env)


class CanonicalUrlTest(unittest.TestCase):
    def test_owner_repo_expands(self):
        self.assertEqual(canonical_repo_url("galiprandi/sudoku"), "https://github.com/galiprandi/sudoku.git")

    def test_userinfo_stripped(self):
        url = canonical_repo_url("https://x-access-token:secret@github.com/o/r.git")
        self.assertEqual(url, "https://github.com/o/r.git")

    def test_ssh_rejected(self):
        with self.assertRaises(AdapterError):
            canonical_repo_url("git@github.com:o/r.git")


class CredentialInjectionTest(unittest.TestCase):
    def test_token_travels_in_env_never_argv(self):
        captured = {}

        real_run = subprocess.run

        def spy(args, **kwargs):
            captured["args"] = list(args)
            captured["env"] = dict(kwargs.get("env") or {})

            class FakeResult:
                returncode = 0
                stdout = ""
                stderr = ""

            return FakeResult()

        with unittest.mock.patch.object(adapter_module.subprocess, "run", spy):
            adapter_module._run_git(["clone", "https://github.com/o/r.git", "/tmp/x"], secret=make_secret())

        from ai_factory_github.secrets import basic_auth_credential

        argv_text = " ".join(captured["args"])
        self.assertNotIn(FAKE_TOKEN, argv_text)
        self.assertNotIn(basic_auth_credential(FAKE_TOKEN), argv_text)
        env = captured["env"]
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.extraHeader")
        # GitHub git smart-HTTP requires Basic x-access-token auth, not Bearer;
        # the plaintext token itself never appears, only the base64 transport
        # encoding, and only in the in-memory process environment.
        self.assertNotIn(FAKE_TOKEN, env["GIT_CONFIG_VALUE_0"])
        self.assertIn(basic_auth_credential(FAKE_TOKEN), env["GIT_CONFIG_VALUE_0"])
        self.assertTrue(env["GIT_CONFIG_VALUE_0"].startswith("Authorization: Basic "))
        self.assertEqual(env["GIT_CONFIG_KEY_1"], "credential.helper")
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "")


class PrepareWorkdirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = RepoFixture(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def prepare(self, workdir=None):
        return prepare_workdir(
            repo=str(self.remote.bare),
            workdir=workdir or (self.root / "work"),
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )

    def test_clone_receipt_and_identity(self):
        receipt = self.prepare()
        workdir = Path(receipt["workdir"])
        self.assertEqual(receipt["base_sha"], self.remote.base_sha)
        self.assertFalse(receipt["empty_repository"])
        self.assertEqual(receipt["credential_scan"]["token_occurrences"], 0)
        name = git(["config", "user.name"], cwd=workdir).stdout.strip()
        email = git(["config", "user.email"], cwd=workdir).stdout.strip()
        self.assertEqual((name, email), (ACTOR_NAME, ACTOR_EMAIL))

    def test_remote_url_credential_free(self):
        receipt = self.prepare()
        self.assertNotIn(FAKE_TOKEN, receipt["remote_url"])
        self.assertNotIn("@", receipt["remote_url"].split("//")[-1].split("/")[0])

    def test_existing_workdir_refused(self):
        workdir = self.root / "work"
        workdir.mkdir()
        with self.assertRaises(AdapterError):
            self.prepare(workdir)

    def test_scan_hit_destroys_workdir_fail_closed(self):
        with unittest.mock.patch.object(
            adapter_module, "scan_workdir_for_credentials", return_value=[".git/config"]
        ):
            workdir = self.root / "work-destroyed"
            with self.assertRaises(AdapterError):
                self.prepare(workdir)
            self.assertFalse(workdir.exists())

    def test_empty_repository_uses_empty_tree_base(self):
        empty_remote = RepoFixture(self.root, name="empty.git", seed=False)
        receipt = prepare_workdir(
            repo=str(empty_remote.bare),
            workdir=self.root / "work-empty",
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )
        self.assertTrue(receipt["empty_repository"])
        self.assertEqual(receipt["base_sha"], EMPTY_TREE_SHA)


class ScanTest(unittest.TestCase):
    def test_planted_token_detected_anywhere_including_dotgit(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            (workdir / ".git").mkdir()
            planted = workdir / ".git" / "config"
            planted.write_text(f"token = {FAKE_TOKEN}\n")
            hits = scan_workdir_for_credentials(workdir, make_secret())
            self.assertIn(".git/config", hits)

    def test_clean_workdir_zero_hits(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "file.txt").write_text("nothing sensitive")
            self.assertEqual(scan_workdir_for_credentials(Path(tmp), make_secret()), [])


class InspectDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = RepoFixture(self.root)
        self.receipt = prepare_workdir(
            repo=str(self.remote.bare),
            workdir=self.root / "work",
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )
        self.workdir = self.root / "work"

    def tearDown(self):
        self.tmp.cleanup()

    def inspect(self):
        return inspect_diff(
            workdir=self.workdir,
            base_sha=self.receipt["base_sha"],
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
        )

    def test_clean_actor_diff_passes_with_machine_readable_report(self):
        actor_commit(self.workdir, "src/app.py", "print('hello')\n")
        report = self.inspect()
        self.assertTrue(report["policy"]["passed"])
        self.assertEqual(report["summary"]["commit_count"], 1)
        self.assertEqual(report["summary"]["file_count"], 1)
        self.assertEqual(report["files"][0]["path"], "src/app.py")
        self.assertGreater(report["files"][0]["additions"], 0)
        self.assertEqual(report["commits"][0]["author_name"], ACTOR_NAME)
        self.assertNotEqual(report["head_sha"], report["base_sha"])

    def test_empty_diff_detected_before_any_actor_commit(self):
        report = self.inspect()
        self.assertFalse(report["policy"]["passed"])
        self.assertIn("empty_diff", [v["rule"] for v in report["policy"]["violations"]])

    def test_workflow_touch_violation(self):
        actor_commit(self.workdir, ".github/workflows/evil.yml", "on: push\n")
        report = self.inspect()
        self.assertFalse(report["policy"]["passed"])
        self.assertIn("denylist_path", [v["rule"] for v in report["policy"]["violations"]])

    def test_authorship_mismatch_detected(self):
        actor_commit(self.workdir, "src/x.py", "x=1\n", name="other.actor", email="other@x.com")
        report = self.inspect()
        self.assertFalse(report["policy"]["passed"])
        self.assertIn("authorship_mismatch", [v["rule"] for v in report["policy"]["violations"]])

    def test_secret_pattern_in_added_content(self):
        fake_pat = "github_pat_" + "A" * 30
        actor_commit(self.workdir, "src/config.py", f'token = "{fake_pat}"\n')
        report = self.inspect()
        self.assertFalse(report["policy"]["passed"])
        violations = [v for v in report["policy"]["violations"] if v["rule"] == "secret_pattern"]
        self.assertTrue(violations)
        self.assertNotIn(fake_pat, str(report))

    def test_removed_secret_does_not_flag(self):
        # Seed a secret into history, then remove it: only added lines scan.
        secreted = self.root / "secreted.git"
        git(["init", "--bare", "-b", "main", str(secreted)])
        seed2 = self.root / "seed2"
        git(["clone", str(secreted), str(seed2)])
        fake_pat = "github_pat_" + "B" * 30
        (seed2 / "leak.py").write_text(f'token = "{fake_pat}"\n')
        git(["add", "leak.py"], cwd=seed2)
        git(["commit", "-m", "seed with secret"], cwd=seed2)
        git(["push", "origin", "main"], cwd=seed2)
        receipt = prepare_workdir(
            repo=str(secreted),
            workdir=self.root / "work2",
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )
        workdir2 = self.root / "work2"
        (workdir2 / "leak.py").write_text('token = "rotated-out"\n')
        git(["add", "leak.py"], cwd=workdir2)
        git(["commit", "-m", "remove secret"], cwd=workdir2, extra_env={
            "GIT_AUTHOR_NAME": ACTOR_NAME, "GIT_COMMITTER_NAME": ACTOR_NAME,
            "GIT_AUTHOR_EMAIL": ACTOR_EMAIL, "GIT_COMMITTER_EMAIL": ACTOR_EMAIL,
        })
        report = inspect_diff(
            workdir=workdir2, base_sha=receipt["base_sha"],
            actor_name=ACTOR_NAME, actor_email=ACTOR_EMAIL,
        )
        secret_violations = [v for v in report["policy"]["violations"] if v["rule"] == "secret_pattern"]
        self.assertEqual(secret_violations, [])


class PushBranchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = RepoFixture(self.root)
        self.receipt = prepare_workdir(
            repo=str(self.remote.bare),
            workdir=self.root / "work",
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )
        self.workdir = self.root / "work"

    def tearDown(self):
        self.tmp.cleanup()

    def push(self):
        return push_branch(
            workdir=self.workdir,
            branch="actor/mp11-test",
            base_sha=self.receipt["base_sha"],
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )

    def test_happy_path_push_reaches_remote(self):
        actor_commit(self.workdir, "src/app.py", "print('hello')\n")
        result = self.push()
        self.assertTrue(result["pushed"])
        self.assertFalse(result["force"])
        remote_sha = self.remote.ref_sha("refs/heads/actor/mp11-test")
        self.assertEqual(remote_sha, result["head_sha"])

    def test_policy_violation_blocks_push_remote_unchanged(self):
        actor_commit(self.workdir, ".github/workflows/evil.yml", "on: push\n")
        with self.assertRaises(PolicyViolationError) as ctx:
            self.push()
        self.assertIsNone(self.remote.ref_sha("refs/heads/actor/mp11-test"))
        rules = [v["rule"] for v in ctx.exception.report["policy"]["violations"]]
        self.assertIn("denylist_path", rules)

    def test_authorship_mismatch_blocks_push(self):
        actor_commit(self.workdir, "src/x.py", "x\n", name="evil", email="evil@x.com")
        with self.assertRaises(PolicyViolationError):
            self.push()
        self.assertIsNone(self.remote.ref_sha("refs/heads/actor/mp11-test"))

    def test_secret_content_blocks_push(self):
        actor_commit(self.workdir, "src/s.py", 't="ghp_abcdefghijklmnopqrstuvwx"\n')
        with self.assertRaises(PolicyViolationError):
            self.push()
        self.assertIsNone(self.remote.ref_sha("refs/heads/actor/mp11-test"))

    def test_empty_diff_blocks_push(self):
        with self.assertRaises(PolicyViolationError):
            self.push()
        self.assertIsNone(self.remote.ref_sha("refs/heads/actor/mp11-test"))

    def test_no_force_capability_anywhere(self):
        actor_commit(self.workdir, "src/app.py", "print('x')\n")
        captured = []
        real_run = subprocess.run

        def spy(args, **kwargs):
            captured.append(list(args))
            return real_run(args, **kwargs)

        with unittest.mock.patch.object(adapter_module.subprocess, "run", spy):
            self.push()
        for argv in captured:
            self.assertNotIn("--force", argv)
            self.assertNotIn("--force-with-lease", argv)
            for arg in argv:
                self.assertFalse(arg.startswith("+"), f"force refspec in {argv}")

    def test_empty_repo_first_commit_cycle(self):
        empty_remote = RepoFixture(self.root, name="empty2.git", seed=False)
        receipt = prepare_workdir(
            repo=str(empty_remote.bare),
            workdir=self.root / "work-empty",
            actor_name=ACTOR_NAME,
            actor_email=ACTOR_EMAIL,
            secret=make_secret(),
        )
        workdir = self.root / "work-empty"
        actor_commit(workdir, "index.html", "<h1>hello</h1>\n", message="first commit")
        report = inspect_diff(
            workdir=workdir, base_sha=receipt["base_sha"],
            actor_name=ACTOR_NAME, actor_email=ACTOR_EMAIL,
        )
        self.assertTrue(report["policy"]["passed"], report["policy"]["violations"])
        result = push_branch(
            workdir=workdir, branch="actor/first", base_sha=receipt["base_sha"],
            actor_name=ACTOR_NAME, actor_email=ACTOR_EMAIL, secret=make_secret(),
        )
        self.assertEqual(empty_remote.ref_sha("refs/heads/actor/first"), result["head_sha"])


class FakeApi:
    """Test double for the GitHubApi seam."""

    def __init__(self, existing=None, created=None):
        self.existing = existing or []
        self.created = created or {"number": 42, "html_url": "https://github.com/o/r/pull/42"}
        self.posts = []
        self.gets = []

    def request(self, method, path, payload=None):
        if method == "GET":
            self.gets.append(path)
            return 200, self.existing
        self.posts.append((path, payload))
        return 201, self.created


class OpenPrTest(unittest.TestCase):
    def test_new_pr_created(self):
        api = FakeApi()
        result = open_pr(
            repo="galiprandi/sudoku", branch="actor/x", base="main",
            title="Title", body="Body", secret=make_secret(), api=api,
        )
        self.assertTrue(result["created"])
        self.assertFalse(result["already_existed"])
        self.assertEqual(result["pr_number"], 42)
        self.assertEqual(len(api.posts), 1)
        self.assertEqual(api.posts[0][1]["head"], "actor/x")

    def test_existing_pr_detected_not_duplicated(self):
        api = FakeApi(existing=[{"number": 7, "html_url": "https://github.com/o/r/pull/7"}])
        result = open_pr(
            repo="galiprandi/sudoku", branch="actor/x", base="main",
            title="T", body="B", secret=make_secret(), api=api,
        )
        self.assertFalse(result["created"])
        self.assertTrue(result["already_existed"])
        self.assertEqual(result["pr_number"], 7)
        self.assertEqual(api.posts, [], "no duplicate PR may be posted")
        self.assertIn("head=galiprandi%3Aactor%2Fx", api.gets[0])


class GitHubApiRedactionTest(unittest.TestCase):
    def test_http_error_body_token_redacted(self):
        body = f'{{"message":"bad credentials for {FAKE_TOKEN}"}}'.encode()
        error = urllib.error.HTTPError(
            "https://api.github.com/x", 401, "Unauthorized", {}, io.BytesIO(body)
        )
        with unittest.mock.patch("urllib.request.urlopen", side_effect=error):
            api = GitHubApi(make_secret())
            with self.assertRaises(AdapterError) as ctx:
                api.request("GET", "/repos/o/r/pulls")
        self.assertNotIn(FAKE_TOKEN, str(ctx.exception))
        self.assertIn("***REDACTED***", str(ctx.exception))

    def test_network_error_redacted(self):
        error = urllib.error.URLError(f"connection failed using {FAKE_TOKEN}")
        with unittest.mock.patch("urllib.request.urlopen", side_effect=error):
            api = GitHubApi(make_secret())
            with self.assertRaises(AdapterError) as ctx:
                api.request("POST", "/repos/o/r/pulls", {})
        self.assertNotIn(FAKE_TOKEN, str(ctx.exception))

    def test_token_only_in_authorization_header_not_url(self):
        captured = {}

        class FakeResponse:
            status = 200

            def read(self):
                return b"[]"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def spy(request, timeout=0):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            return FakeResponse()

        with unittest.mock.patch("urllib.request.urlopen", spy):
            api = GitHubApi(make_secret())
            api.request("GET", "/repos/o/r/pulls")
        self.assertNotIn(FAKE_TOKEN, captured["url"])
        self.assertEqual(captured["headers"].get("Authorization"), f"Bearer {FAKE_TOKEN}")


if __name__ == "__main__":
    unittest.main()


class PushReconciliationTest(unittest.TestCase):
    def test_repeat_push_is_remote_reconciled_and_non_mutating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = RepoFixture(root)
            receipt = prepare_workdir(
                repo=str(remote.bare), workdir=root / "work",
                actor_name=ACTOR_NAME, actor_email=ACTOR_EMAIL, secret=make_secret(),
            )
            workdir = root / "work"
            actor_commit(workdir, "src/app.py", "print('hello')\n")
            first = push_branch(
                workdir=workdir, branch="actor/reconcile", base_sha=receipt["base_sha"],
                actor_name=ACTOR_NAME, actor_email=ACTOR_EMAIL, secret=make_secret(),
            )
            second = push_branch(
                workdir=workdir, branch="actor/reconcile", base_sha=receipt["base_sha"],
                actor_name=ACTOR_NAME, actor_email=ACTOR_EMAIL, secret=make_secret(),
            )
            self.assertEqual(first["head_sha"], second["head_sha"])
            self.assertTrue(second["remote_reconciled"])
            self.assertEqual(remote.ref_sha("refs/heads/actor/reconcile"), second["head_sha"])
